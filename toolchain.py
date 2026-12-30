"""Build a matched native Rust compiler, Wasm Rust compiler and Wasm linker.

The Rust build adapts rust-playground-inbrowser's build-rustc.sh (see THIRD_PARTY.md).
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent
HOST = "x86_64-unknown-linux-gnu"
WASI = "wasm32-wasip1-threads"
TARGET = "wasm32-unknown-unknown"
RECIPES = {p.parent.name: p.parent for p in (ROOT / "recipes").glob("*/recipe.toml")}
STD_DIR = f"/sysroot/lib/rustlib/{TARGET}/lib"
SMOKE = '''#[unsafe(no_mangle)]
pub extern "C" fn answer(n: u32) -> u32 {
    format!("{n}").parse::<u32>().unwrap() + 1
}
'''


class Toolchain:
    """All consumers use the same recipe, stage 1 sysroot and Wasm programs."""

    def __init__(self, nightly):
        self.nightly = nightly
        self.recipe = RECIPES[nightly]
        self.pins = tomllib.loads((self.recipe / "recipe.toml").read_text())
        self.out = ROOT / "build" / nightly
        self.receipt = self.out / "recipe-sha256.json"
        self.stage1 = self.out / "rust/build" / HOST / "stage1"
        self.std = self.stage1 / "lib/rustlib" / TARGET / "lib"
        self.sdk = self.out / Path(self.pins["wasi_sdk"]["url"]).name.removesuffix(".tar.gz")
        self.kernel = self.out / "browser-kernel"
        self.programs = {
            "rustc": self.out / "rust/build" / WASI / "stage2/bin/rustc.wasm",
            "wasm-ld": self.out / "build-wild" / WASI / "release/wild.wasm",
        }

    def recipe_hashes(self):
        return {name: sha256(self.recipe / name) for name in
                ("recipe.toml", "bootstrap.toml", "rust.patch", "wild.patch")}

    def cargo(self):
        rustup = ["rustup", "which", "--toolchain", self.nightly]
        rustc = subprocess.check_output([*rustup, "rustc"], text=True).strip()
        version = subprocess.check_output([rustc, "-vV"], text=True).splitlines()
        if f"host: {HOST}" not in version or f'commit-hash: {self.pins["rust"]}' not in version:
            sys.exit("installed nightly does not match the recipe's Rust commit and Linux x86-64 host")
        return subprocess.check_output([*rustup, "cargo"], text=True).strip()

    def configure(self):
        for key in ("RUSTC", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS"):
            os.environ.pop(key, None)
        os.environ["CARGO_HOME"] = str(self.out / "cargo-home")


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def phase(name):
    # The runner samples free space outside the container. Mark the active
    # phase rather than inferring it from compiler or download logs.
    if marker := os.environ.get("WEBSANDBOX_PHASE_FILE"):
        Path(marker).write_text(name)
    print(f"== {name} ==", flush=True)


def run(*args, **kwargs):
    print("+", *args, flush=True)
    subprocess.run(args, check=True, **kwargs)


def checkout(path, repo, revision):
    run("git", "init", "-q", path)
    run("git", "remote", "add", "origin", f"https://github.com/{repo}", cwd=path)
    run("git", "fetch", "--depth=1", "--no-tags", "origin", revision, cwd=path)
    run("git", "checkout", "--quiet", "--detach", revision, cwd=path)


def sources(recipe, pins, out):
    for name, repo in [("rust", "rust-lang/rust"), ("wild", "wild-linker/wild")]:
        checkout(out / name, repo, pins[name])
        run("git", "apply", "--whitespace=error", recipe / f"{name}.patch", cwd=out / name)


def fetch_sdk(pin, out):
    archive = out / "wasi-sdk.tar.gz"
    run("curl", "-fL", "-o", archive, pin["url"])
    if sha256(archive) != pin["sha256"]:
        sys.exit(f"Incorrect SHA-256 for {archive}; not extracting it")
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")


def bootstrap_config(recipe, sdk):
    return (recipe / "bootstrap.toml").read_text().replace("@SDK@", str(sdk))


def build_rust(rust, recipe, sdk, jobs):
    (rust / "bootstrap.toml").write_text(bootstrap_config(recipe, sdk))
    # Both invocations must give stage 1 identical flags. An explicit target
    # table does not inherit rust.rustflags.
    settings = ["-j", jobs, "--set", "rust.remap-debuginfo=true"]
    for table in ["rust", f"target.{HOST}", f"target.{WASI}", "target.wasm32-wasip1"]:
        settings += ["--set", f'{table}.rustflags=["-Ztranslate-remapped-path-to-local-path=no"]']
    run(sys.executable, "-I", "x.py", "install", *settings, cwd=rust)
    run(sys.executable, "-I", "x.py", "build", "library", "--stage", "1", "--host", HOST,
        "--target", f"{HOST},wasm32-wasip1,{WASI},{TARGET}", *settings, cwd=rust)


def build_wild(out, cargo, stage1, sdk, jobs):
    # The patched compiler leaves WASI startup objects to the caller.
    crt = stage1 / "lib/rustlib" / WASI / "lib/self-contained"
    env = dict(os.environ,
               RUSTC=str(stage1 / "bin/rustc"),
               CC_wasm32_wasip1_threads=str(sdk / "bin/clang"),
               AR_wasm32_wasip1_threads=str(sdk / "bin/llvm-ar"),
               CFLAGS_wasm32_wasip1_threads=f"--sysroot={sdk}/share/wasi-sysroot",
               CARGO_TARGET_WASM32_WASIP1_THREADS_LINKER=str(sdk / "bin/wasm-ld"),
               CARGO_TARGET_WASM32_WASIP1_THREADS_RUSTFLAGS=
               f"-L {crt} -Clink-arg={crt}/crt1-command.o")
    run(cargo, "build", "--locked", "--release", "-p", "wild-linker", "--target", WASI,
        "--target-dir", out / "build-wild", "-j", jobs, cwd=out / "wild", env=env)


def snippet_plan():
    source, output = "/work/snippet.rs", "/work/snippet.wasm"
    return {
        "source": source, "output": output,
        "args": [source, "--edition=2024", "--crate-type=cdylib", f"--target={TARGET}",
                 "--sysroot=/sysroot", "-Zthreads=1", "-Clinker=wasm-ld", "-Clinker-flavor=wasm-ld",
                 "-o", output],
        "env": {"CARGO_CRATE_NAME": "snippet", "CARGO_PKG_NAME": "snippet",
                "CARGO_PKG_VERSION": "0.0.0", "CARGO_MANIFEST_DIR": "/work"},
    }


def smoke_test(kernel, programs, mounts, plan, code):
    """Exercise the same compiler inputs a host will mount for a snippet."""
    options = []
    for guest, host in mounts.items():
        options += ["--dir", f"{host}={guest}"]
    for name, value in plan["env"].items():
        options += ["--env", f"{name}={value}"]
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        (Path(tmp) / Path(plan["source"]).name).write_text(code)
        wasm = Path(tmp) / "result.wasm"
        run("node", kernel / "run.js", *options, "--dir", f"{tmp}=/work",
            "--program", f'wasm-ld={programs["wasm-ld"]}', "--save", f'{plan["output"]}={wasm}',
            programs["rustc"], *plan["args"])
        run("node", "-e", '''
const bytes = require("node:fs").readFileSync(process.argv[1]);
const { exports } = new WebAssembly.Instance(new WebAssembly.Module(bytes));
require("node:assert/strict").equal(exports.answer(41), 42);
''', wasm)
    print("Wasm compile, link and run passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nightly", choices=sorted(RECIPES))
    parser.add_argument("-j", "--jobs", type=int, default=8)
    parser.add_argument("--check-patches", action="store_true", help="apply both patches in a temporary tree and stop")
    args = parser.parse_args()
    tools = Toolchain(args.nightly)
    out = tools.out
    out.parent.mkdir(exist_ok=True)
    if args.check_patches:
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            sources(tools.recipe, tools.pins, Path(tmp))
        return

    if args.jobs < 1:
        parser.error("use a positive job count")
    # Cargo splits flags on whitespace. Bootstrap uses quoted TOML strings
    # and colon-separated library paths. Node splits --dir at the first '='.
    for c in str(out):
        if not c.isprintable() or c.isspace() or c in ('"', "\\", ":", "="):
            parser.error(f"unsupported character {c!r} in checkout path")
    if out.exists():
        parser.error(f"{out} already exists; move it aside before rebuilding")
    cargo = tools.cargo()
    # Capture the inputs before using them. Only a successful smoke test
    # earns a receipt, so a partial build cannot be repacked as a candidate.
    inputs = tools.recipe_hashes()
    out.mkdir()
    phase("Fetch sources and WASI SDK")
    sources(tools.recipe, tools.pins, out)
    checkout(tools.kernel, "ryancbuckley/browser-kernel", tools.pins["browser_kernel"])
    fetch_sdk(tools.pins["wasi_sdk"], out)
    tools.configure()
    os.environ["WASI_SDK_PATH"] = str(tools.sdk)
    jobs = str(args.jobs)
    phase("Bootstrap Rust and build sysroots")
    build_rust(out / "rust", tools.recipe, tools.sdk, jobs)
    phase("Build Wild")
    build_wild(out, cargo, tools.stage1, tools.sdk, jobs)
    phase("Toolchain smoke test")
    smoke_test(tools.kernel, tools.programs, {STD_DIR: tools.std}, snippet_plan(), SMOKE)
    tools.receipt.write_text(json.dumps(inputs, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(str(error))

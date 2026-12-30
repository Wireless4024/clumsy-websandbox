"""Build a matched native Rust compiler, Wasm Rust compiler and Wasm linker."""

import argparse
import hashlib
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
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != pin["sha256"]:
            sys.exit(f"Incorrect SHA-256 for {archive}; not extracting it")
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")
    return out / pin["url"].split("/")[-1].removesuffix(".tar.gz")


def build_rust(rust, recipe, sdk, jobs):
    # Adapted from rust-playground-inbrowser's build-rustc.sh (see THIRD_PARTY.md).
    config = (recipe / "bootstrap.toml").read_text().replace("@SDK@", str(sdk))
    (rust / "bootstrap.toml").write_text(config)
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


def smoke_test(out, kernel):
    """Use the Wasm binaries, not the native bootstrap compiler or linker."""
    rustc = out / "rust/build" / WASI / "stage2/bin/rustc.wasm"
    linker = out / "build-wild" / WASI / "release/wild.wasm"
    std = out / "rust/build" / HOST / "stage1/lib/rustlib" / TARGET / "lib"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        source = Path(tmp) / "smoke.rs"
        source.write_text('''#[unsafe(no_mangle)]
pub extern "C" fn answer(n: u32) -> u32 {
    format!("{n}").parse::<u32>().unwrap() + 1
}
''')
        wasm = source.with_suffix(".wasm")
        run("node", kernel / "run.js", "--dir", f"{std}=/sysroot/lib/rustlib/{TARGET}/lib",
            "--dir", f"{tmp}=/work", "--program", f"wasm-ld={linker}",
            "--save", f"/work/smoke.wasm={wasm}", rustc, "/work/smoke.rs", "--edition=2024",
            "--crate-type=cdylib", f"--target={TARGET}", "--sysroot=/sysroot", "-Zthreads=1",
            "-Clinker=wasm-ld", "-Clinker-flavor=wasm-ld", "-o", "/work/smoke.wasm")
        run("node", "-e", '''
const bytes = require("node:fs").readFileSync(process.argv[1]);
const { exports } = new WebAssembly.Instance(new WebAssembly.Module(bytes));
require("node:assert/strict").equal(exports.answer(41), 42);
''', wasm)
    print("Wasm compile, link and run passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nightly", choices=sorted(p.parent.name for p in (ROOT / "recipes").glob("*/recipe.toml")))
    parser.add_argument("-j", "--jobs", type=int, default=8)
    parser.add_argument("--check-patches", action="store_true", help="apply both patches in a temporary tree and stop")
    args = parser.parse_args()
    recipe = ROOT / "recipes" / args.nightly
    pins = tomllib.loads((recipe / "recipe.toml").read_text())
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    if args.check_patches:
        with tempfile.TemporaryDirectory(dir=build) as tmp:
            sources(recipe, pins, Path(tmp))
        return

    out = build / args.nightly
    if args.jobs < 1:
        parser.error("use a positive job count")
    # Cargo splits flags on whitespace. Bootstrap uses quoted TOML strings
    # and colon-separated library paths. Node splits --dir at the first '='.
    for c in str(out):
        if not c.isprintable() or c.isspace() or c in ('"', "\\", ":", "="):
            parser.error(f"unsupported character {c!r} in checkout path")
    if out.exists():
        parser.error(f"{out} already exists; move it aside before rebuilding")
    rustup = ["rustup", "which", "--toolchain", args.nightly]
    cargo = subprocess.check_output([*rustup, "cargo"], text=True).strip()
    rustc = subprocess.check_output([*rustup, "rustc"], text=True).strip()
    version = subprocess.check_output([rustc, "-vV"], text=True).splitlines()
    if f"host: {HOST}" not in version or f'commit-hash: {pins["rust"]}' not in version:
        parser.error("installed nightly does not match the recipe's Rust commit and Linux x86-64 host")

    out.mkdir()
    sources(recipe, pins, out)
    kernel = out / "browser-kernel"
    checkout(kernel, "ryancbuckley/browser-kernel", pins["browser_kernel"])
    sdk = fetch_sdk(pins["wasi_sdk"], out)
    for key in ("RUSTC", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS"):
        os.environ.pop(key, None)
    os.environ.update(CARGO_HOME=str(out / "cargo-home"), WASI_SDK_PATH=str(sdk))
    jobs = str(args.jobs)
    build_rust(out / "rust", recipe, sdk, jobs)
    build_wild(out, cargo, out / "rust/build" / HOST / "stage1", sdk, jobs)
    smoke_test(out, kernel)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(str(error))

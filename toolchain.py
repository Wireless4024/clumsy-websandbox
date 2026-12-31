"""Build a matched native Rust compiler, Wasm Rust compiler and Wasm linker.

The Rust build adapts rust-playground-inbrowser's build-rustc.sh (see THIRD_PARTY.md).
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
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
        self.clang = self.out / "clang"
        self.kernel = self.out / "browser-kernel"
        self.programs = {
            "rustc": self.out / "rust/build" / WASI / "stage2/bin/rustc.wasm",
            "wasm-ld": self.out / "build-wild" / WASI / "release/wild.wasm",
        }

    def recipe_hashes(self):
        inputs = ("recipe.toml", "bootstrap.toml", "link.py", "rust.patch", "wild.patch")
        return {"toolchain.py": sha256(ROOT / "toolchain.py")} | {
            name: sha256(self.recipe / name) for name in inputs}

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


def download(pin, archive):
    run("curl", "-fL", "-o", archive, pin["url"])
    if sha256(archive) != pin["sha256"]:
        sys.exit(f"Incorrect SHA-256 for {archive}; not extracting it")


def fetch_sdk(pin, out):
    archive = out / "wasi-sdk.tar.gz"
    download(pin, archive)
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")


def fetch_clang(pin, clang):
    archive = clang.parent / "clang.tar.xz"
    download(pin, archive)
    name = Path(pin["url"]).name.removesuffix(".tar.xz")
    clang.mkdir()
    # No prebuilt C++ headers, CRT objects, libraries or config files.
    run("tar", "-xf", archive, "-C", clang, "--strip-components=1",
        *(f"{name}/{path}" for path in ("bin/clang-22", "bin/lld", "bin/llvm-ar", "lib/clang/22/include")))
    archive.unlink()
    for alias, target in (("clang", "clang-22"), ("clang++", "clang-22"),
                          ("ld.lld", "lld"), ("llvm-ranlib", "llvm-ar")):
        (clang / "bin" / alias).symlink_to(target)


def build_runtimes(llvm, clang, recipe, jobs):
    # Standalone builds install only into our private Clang tree. Nothing
    # from the build compiler's runtime libraries belongs in the kit.
    def build(source, prefix, *options):
        directory = clang.parent / f"build-{source.name}"
        run("cmake", "-S", source, "-B", directory, "-G", "Unix Makefiles",
            "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_INSTALL_PREFIX={prefix}",
            f"-DCMAKE_C_COMPILER={clang}/bin/clang", f"-DCMAKE_CXX_COMPILER={clang}/bin/clang++",
            f"-DCMAKE_AR={clang}/bin/llvm-ar", f"-DCMAKE_RANLIB={clang}/bin/llvm-ranlib",
            "-DLLVM_ENABLE_PER_TARGET_RUNTIME_DIR=OFF", *options)
        run("cmake", "--build", directory, "-j", jobs, "--target", "install")

    resource = clang / "lib/clang/22"
    build(llvm / "compiler-rt/lib/builtins", resource, "-DCMAKE_DISABLE_FIND_PACKAGE_LLVM=ON",
          f"-DCMAKE_C_COMPILER_TARGET={HOST}", "-DCOMPILER_RT_DEFAULT_TARGET_ONLY=ON",
          "-DCOMPILER_RT_BUILD_CRT=ON")
    # These static archives also supply objects to the shared libLLVM.
    build(llvm / "runtimes", clang, "-DCMAKE_POSITION_INDEPENDENT_CODE=ON",
          "-DLLVM_ENABLE_RUNTIMES=libunwind;libcxxabi;libcxx",
          "-DLIBCXXABI_USE_LLVM_UNWINDER=ON", "-DLIBCXX_ENABLE_STATIC_ABI_LIBRARY=ON",
          *(f"-D{lib}_{option}" for lib in ("LIBUNWIND", "LIBCXXABI", "LIBCXX")
            for option in ("ENABLE_SHARED=OFF", "USE_COMPILER_RT=ON", "INCLUDE_TESTS=OFF")))

    (clang / "links").mkdir()
    linker = clang / "bin/link.py"
    shutil.copyfile(recipe / linker.name, linker)
    linker.chmod(0o755)
    # Also applies to Rust's native C/C++ dependencies and to the linker
    # invoked by rustc, not the WASI SDK or downstream build scripts.
    common = ("--rtlib=compiler-rt --unwindlib=none --ld-path=<CFGDIR>/link.py\n"
              "-L<CFGDIR>/../lib\n")
    (clang / "bin/clang.cfg").write_text(common)
    (clang / "bin/clang++.cfg").write_text(
        common + "-stdlib=libc++ -nostdinc++ -isystem <CFGDIR>/../include/c++/v1\n")


def bootstrap_config(tools):
    return ((tools.recipe / "bootstrap.toml").read_text()
            .replace("@SDK@", str(tools.sdk)).replace("@CLANG@", str(tools.clang)))


def build_rust(tools, jobs):
    rust = tools.out / "rust"
    (rust / "bootstrap.toml").write_text(bootstrap_config(tools))
    # Both invocations must give stage 1 identical flags. An explicit target
    # table does not inherit rust.rustflags.
    settings = ["-j", jobs, "--set", "rust.remap-debuginfo=true"]
    for table in ["rust", f"target.{HOST}", f"target.{WASI}", "target.wasm32-wasip1"]:
        settings += ["--set", f'{table}.rustflags=["-Ztranslate-remapped-path-to-local-path=no"]']
    run(sys.executable, "-I", "x.py", "install", *settings, cwd=rust)
    run(sys.executable, "-I", "x.py", "build", "library", "--stage", "1", "--host", HOST,
        "--target", f"{HOST},wasm32-wasip1,{WASI},{TARGET}", *settings, cwd=rust)


def wild_command(tools, cargo):
    # The build and the offline notice inventory must select the same units.
    stage1, sdk = tools.stage1, tools.sdk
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
    return [cargo, "build", "--locked", "--release", "-p", "wild-linker", "--target", WASI,
            "--target-dir", tools.out / "build-wild"], env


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
    phase("Build LLVM host runtimes")
    run("git", "submodule", "update", "--init", "--depth=1", "src/llvm-project", cwd=out / "rust")
    fetch_clang(tools.pins["clang"], tools.clang)
    build_runtimes(out / "rust/src/llvm-project", tools.clang, tools.recipe, jobs)
    phase("Bootstrap Rust and build sysroots")
    build_rust(tools, jobs)
    phase("Build Wild")
    command, env = wild_command(tools, cargo)
    run(*command, "-j", jobs, cwd=out / "wild", env=env)
    phase("Toolchain smoke test")
    smoke_test(tools.kernel, tools.programs, {STD_DIR: tools.std}, snippet_plan(), SMOKE)
    tools.receipt.write_text(json.dumps(inputs, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(str(error))

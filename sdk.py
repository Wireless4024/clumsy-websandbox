"""Stage the browser SDK and its runtime dependencies from a built toolchain."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from toolchain import RECIPES, ROOT, TARGET, Toolchain


def build_decoder(tools, dest):
    # Wild already builds Zstandard. Use that exact source rather than fetching
    # a second copy or requiring a browser with DecompressionStream("zstd").
    lock = tomllib.loads((tools.out / "wild/Cargo.lock").read_text())
    version, = [p["version"] for p in lock["package"] if p["name"] == "zstd-sys"]
    sources = list(tools.out.glob(f"cargo-home/registry/src/*/zstd-sys-{version}/zstd"))
    if len(sources) != 1:
        sys.exit(f"expected one copy of Wild's zstd-sys {version} under {tools.out}/cargo-home")
    zstd = sources[0]
    lib = zstd / "lib"
    common = ("debug", "entropy_common", "error_private", "fse_decompress", "xxhash", "zstd_common")
    decoder = ("huf_decompress", "zstd_ddict", "zstd_decompress", "zstd_decompress_block")
    subprocess.run([
        tools.sdk / "bin/clang", "--target=wasm32-wasip1", "-mexec-model=reactor", "-O3", "-mbulk-memory",
        "-DNDEBUG", "-DZSTD_DISABLE_ASM", "-DZSTD_LEGACY_SUPPORT=0",
        *(lib / "common" / f"{name}.c" for name in common),
        *(lib / "decompress" / f"{name}.c" for name in decoder),
        "-Wl,--strip-all,--export=malloc,--export=free,--export=ZSTD_decompress", "-o", dest / "zstd.wasm",
    ], check=True)
    (dest / "ZSTD-LICENSE.txt").write_text(
        "Includes xxHash, Copyright (c) Yann Collet - Meta Platforms, Inc\n\n" +
        (zstd / "LICENSE").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nightly", choices=sorted(RECIPES))
    parser.add_argument("-o", "--output", type=Path, help="new directory (default: build/sdk/<nightly>)")
    args = parser.parse_args()
    tools = Toolchain(args.nightly)
    rustc = tools.stage1 / "bin/rustc"
    if not tools.kernel.is_dir() or not tools.sdk.is_dir() or not rustc.is_file():
        parser.error(f"first build the toolchain: python3 -I toolchain.py {args.nightly}")
    out = args.output or ROOT / "build/sdk" / args.nightly
    if out.exists():
        parser.error(f"{out} already exists; choose a new output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "sdk"
        (stage / "kernel").mkdir(parents=True)
        for name in ("kernel.js", "fs.js", "browser-host.js", "thread-worker.js", "LICENSE"):
            shutil.copyfile(tools.kernel / name, stage / "kernel" / name)
        for name in ("websandbox.js", "compiler.js", "payload.js", "snippet.js"):
            shutil.copyfile(ROOT / "sdk" / name, stage / name)
        for name in ("NOTICE.md", "LICENSE-MIT", "LICENSE-APACHE"):
            shutil.copyfile(ROOT / name, stage / name)
        subprocess.run([
            rustc, "sdk/main.rs", "--edition=2024", "--crate-type=rlib", "--crate-name=websandbox",
            f"--target={TARGET}", f"--remap-path-prefix={ROOT}=.", "-Ztranslate-remapped-path-to-local-path=no",
            "-o", (stage / "libwebsandbox.rlib").resolve(),
        ], cwd=ROOT, check=True)
        build_decoder(tools, stage)
        stage.rename(out)
    print(f"SDK ready: {out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

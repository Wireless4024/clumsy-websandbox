"""Stage the browser SDK and its runtime dependencies from a built toolchain."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notices
from crate_notices import locked_crate
from toolchain import RECIPES, ROOT, TARGET, Toolchain


def build_scripts(work, stage):
    # Build both halves together. The archive and mdBook consumers need no npm,
    # and a locally edited adapter cannot drift from the SDK it was built with.
    tsc = ROOT / "node_modules/.bin/tsc"
    if not tsc.is_file():
        sys.exit("install the WebSandbox development tools with npm ci --ignore-scripts")
    subprocess.run([tsc, "--outDir", work.resolve()], cwd=ROOT, check=True)
    for name in ("websandbox.js", "websandbox.d.ts", "plugin.d.ts", "compiler.js", "payload.js", "snippet.js"):
        shutil.copyfile(work / "sdk" / name, stage / name)
    adapter = stage / "mdbook"
    adapter.mkdir()
    for script in (work / "mdbook").glob("*.js"):
        shutil.copyfile(script, adapter / script.name)
    shutil.copyfile(ROOT / "mdbook/run-snippets.css", adapter / "run-snippets.css")


def build_decoder(tools, packages, work, dest):
    # Cargo's unpacked sources may have been edited. Take both the decoder
    # and its license from the archive pinned by Wild's lockfile.
    package, = [p for p in packages if p["name"] == "zstd-sys"]
    source = locked_crate(tools, package)
    with tarfile.open(source) as archive:
        archive.extractall(work, filter="data")
    zstd = work / source.stem / "zstd"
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
        # A source SDK is unpinned. A packaged SDK stores its plain payload ID
        # here instead. Missing metadata must not disable the pairing check.
        (stage / "base.json").write_text("null\n")
        for name in ("kernel.js", "fs.js", "browser-host.js", "thread-worker.js", "LICENSE"):
            shutil.copyfile(tools.kernel / name, stage / "kernel" / name)
        build_scripts(Path(tmp) / "js", stage)
        for name in ("NOTICE.md", "LICENSE-MIT", "LICENSE-APACHE"):
            shutil.copyfile(ROOT / name, stage / name)
        subprocess.run([
            rustc, "sdk/main.rs", "--edition=2024", "--crate-type=rlib", "--crate-name=websandbox",
            f"--target={TARGET}", f"--remap-path-prefix={ROOT}=.", "-Ztranslate-remapped-path-to-local-path=no",
            "-o", (stage / "libwebsandbox.rlib").resolve(),
        ], cwd=ROOT, check=True)
        packages = tomllib.loads((tools.out / "wild/Cargo.lock").read_text())["package"]
        build_decoder(tools, packages, Path(tmp), stage)
        licenses = stage / "licenses"
        hashes = notices.stage(tools, "browser", licenses, packages, stage)
        (stage / "notices.json").write_text(json.dumps(hashes, indent=2) + "\n")
        stage.rename(out)
    print(f"SDK ready: {out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

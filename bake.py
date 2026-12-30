"""Bake a verified Rust-to-Wasm payload from a toolchain and optional Cargo workspace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

# Python -I deliberately leaves the script directory out of the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from crates import build_crates
from toolchain import RECIPES, ROOT, SMOKE, STD_DIR, TARGET, Toolchain, smoke_test, snippet_plan


def pack(payload, tools, files, plan, jobs):
    blobs = payload / "blobs"
    blobs.mkdir(parents=True)

    def compress(path):
        with tempfile.TemporaryDirectory(dir=blobs) as tmp:
            frame = Path(tmp) / "file.zst"
            subprocess.run(["zstd", "-q", "-19", "--single-thread", "--check", "-o", frame, path], check=True)
            with frame.open("rb") as f:
                name = hashlib.file_digest(f, "sha256").hexdigest() + ".zst"
            stored = frame.stat().st_size
            frame.replace(blobs / name)
        return {"blob": name, "size": path.stat().st_size, "stored": stored}

    manifest = {"format": 1, "nightly": tools.nightly, "rust": tools.pins["rust"], "target": TARGET, **plan}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for group, paths in [("programs", tools.programs), ("files", files)]:
            manifest[group] = dict(zip(paths, pool.map(compress, paths.values())))
    manifest["size"] = sum(f["size"] for group in ("programs", "files") for f in manifest[group].values())
    manifest["stored"] = sum(p.stat().st_size for p in blobs.iterdir())
    manifest["id"] = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    (payload / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    print(f'Packed {len(files)} files and two programs: {manifest["size"]:,} → {manifest["stored"]:,} bytes')


def verify(kernel, payload, tmp, code):
    """Use only the packed programs and guest files, not the build tree."""
    manifest = json.loads((payload / "manifest.json").read_text())

    def unpack(entry, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["zstd", "-qd", "-o", path, payload / "blobs" / entry["blob"]], check=True)
        return path

    programs = {name: unpack(entry, tmp / name) for name, entry in manifest["programs"].items()}
    mounts = {}
    for guest, entry in manifest["files"].items():
        path = unpack(entry, tmp / "guest" / guest.removeprefix("/"))
        mounts[str(Path(guest).parent)] = path.parent
    smoke_test(kernel, programs, mounts, manifest, code)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preset", type=Path, help="TOML file selecting the nightly, libraries and smoke test")
    parser.add_argument("--workspace", type=Path, help="Cargo workspace root containing Cargo.toml and Cargo.lock")
    parser.add_argument("-o", "--output", type=Path, help="new directory (default: build/payloads/<preset>)")
    parser.add_argument("-j", "--jobs", type=int, default=8)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("use a positive job count")
    preset = tomllib.loads(args.preset.read_text())
    unknown = preset.keys() - {"nightly", "packages", "features", "default-features", "test"}
    if unknown:
        parser.error(f"unknown preset keys: {sorted(unknown)}")
    if not isinstance(preset.get("nightly"), str) or preset["nightly"] not in RECIPES:
        parser.error(f"choose a nightly from {sorted(RECIPES)}")
    if "test" in preset and not isinstance(preset["test"], str):
        parser.error("test must be a path to a Rust snippet")
    for key in ("packages", "features"):
        values = preset.get(key, [])
        if not isinstance(values, list) or not all(isinstance(s, str) and s for s in values):
            parser.error(f"{key} must be an array of nonempty strings")
    if not isinstance(preset.get("default-features", True), bool):
        parser.error("default-features must be a boolean")
    if preset.get("packages"):
        if not args.workspace or not all((args.workspace / f).is_file() for f in ("Cargo.toml", "Cargo.lock")):
            parser.error("packages require --workspace with Cargo.toml and Cargo.lock")
    elif args.workspace or {"features", "default-features"}.intersection(preset):
        parser.error("workspace and feature selection require packages")
    code = (args.preset.parent / preset["test"]).read_text() if "test" in preset else SMOKE
    tools = Toolchain(preset["nightly"])
    if not tools.std.is_dir() or not all(p.is_file() for p in tools.programs.values()):
        parser.error(f"first build the toolchain: python3 -I toolchain.py {tools.nightly}")
    out = args.output or ROOT / "build/payloads" / args.preset.stem
    if out.exists():
        parser.error(f"{out} already exists; choose a new output directory")

    plan = snippet_plan()
    files = {f"{STD_DIR}/{p.name}": p for p in tools.std.iterdir() if p.suffix in (".rlib", ".rmeta")}
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as work:
        tmp = Path(work)
        if args.workspace:
            files.update(build_crates(tools, args.workspace.resolve(), preset, tmp, args.jobs, plan))
        # Never expose a half-built payload as the requested output.
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as stage:
            payload = Path(stage) / "payload"
            pack(payload, tools, files, plan, args.jobs)
            verify(tools.kernel, payload, tmp / "unpacked", code)
            payload.rename(out)
    print(f"Payload ready: {out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, tomllib.TOMLDecodeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

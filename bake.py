"""Bake a verified Rust-to-Wasm payload from a toolchain and optional Cargo workspace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

# Python -I deliberately leaves the script directory out of the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from crates import build_crates
from toolchain import RECIPES, ROOT, SMOKE, STD_DIR, TARGET, Toolchain, sha256, smoke_test, snippet_plan


BASE = ROOT / "build/payloads/plain"


def payload_id(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def release_base(tools):
    # Only a packaged recipe pins a base. A source build must never silently
    # pick up an earlier bake from the output directory.
    if "base" not in tools.pins:
        return None
    manifest = json.loads((BASE / "manifest.json").read_text())
    expected = tools.pins["base"]
    if (manifest.pop("id", None) != expected or payload_id(manifest) != expected
            or manifest["nightly"] != tools.nightly or manifest["rust"] != tools.pins["rust"]
            or manifest["target"] != TARGET):
        sys.exit("browser payload does not match the packaged toolchain")
    return manifest


def pack(payload, tools, files, plan, jobs, base):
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
    if base is not None:
        manifest["base"] = tools.pins["base"]
        for group in ("programs", "files"):
            manifest[group] = base[group]
            for entry in base[group].values():
                name = entry["blob"]
                shutil.copyfile(BASE / "blobs" / name, blobs / name)
                with (blobs / name).open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() + ".zst" != name:
                        sys.exit(f"corrupt browser payload blob: {name}")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        def packed(paths):
            return dict(zip(paths, pool.map(compress, paths.values())))

        if base is None:
            manifest["programs"] = packed(tools.programs)
        manifest.setdefault("files", {}).update(packed(files))
    manifest["size"] = sum(f["size"] for group in ("programs", "files") for f in manifest[group].values())
    manifest["stored"] = sum(p.stat().st_size for p in blobs.iterdir())
    manifest["id"] = payload_id(manifest)
    (payload / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    print(f'Packed {len(manifest["files"])} files and two programs: {manifest["size"]:,} → {manifest["stored"]:,} bytes')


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
    unknown = preset.keys() - {"nightly", "packages", "features", "default-features", "test", "notices"}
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
    elif args.workspace or {"features", "default-features", "notices"}.intersection(preset):
        parser.error("workspace, features and notices require packages")
    supplement = ""
    if "notices" in preset:
        if not isinstance(preset["notices"], str) or not preset["notices"]:
            parser.error("notices must be a path to additional crate notices")
        supplement = (args.preset.parent / preset["notices"]).read_bytes().decode()
        if not supplement.strip():
            parser.error("empty crate notices file")
    code = (args.preset.parent / preset["test"]).read_text() if "test" in preset else SMOKE
    tools = Toolchain(preset["nightly"])
    base = release_base(tools)
    if base is None and (not tools.std.is_dir() or not all(p.is_file() for p in tools.programs.values())):
        parser.error(f"first build the toolchain: python3 -I toolchain.py {tools.nightly}")
    out = args.output or ROOT / "build/payloads" / args.preset.stem
    if out.exists():
        parser.error(f"{out} already exists; choose a new output directory")

    plan = snippet_plan()
    files = {}
    if base is None:
        files = {f"{STD_DIR}/{p.name}": p for p in tools.std.iterdir() if p.suffix in (".rlib", ".rmeta")}
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as work:
        tmp = Path(work)
        if args.workspace:
            libraries, notices = build_crates(tools, args.workspace.resolve(), preset, tmp, args.jobs, plan)
            files.update(libraries)
        # Never expose a half-built payload as the requested output.
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as stage:
            payload = Path(stage) / "payload"
            if args.workspace:
                payload.mkdir()
                if supplement:
                    notices += "\n=== Additional notices from the preset author ===\n\n" + supplement
                path = payload / "CRATE-NOTICES.txt"
                path.write_text(notices, encoding="utf-8")
                plan["crate_notices_sha256"] = sha256(path)
            pack(payload, tools, files, plan, args.jobs, base)
            verify(tools.kernel, payload, tmp / "unpacked", code)
            payload.rename(out)
    print(f"Payload ready: {out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

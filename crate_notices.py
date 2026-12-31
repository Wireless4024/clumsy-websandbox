"""Collect notices for Cargo packages, without fetching sources or changing resolutions."""

from functools import cache
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tomllib

from toolchain import sha256


def locked_packages(packages):
    return {f"{p['source']}#{p['name']}@{p['version']}": p for p in packages if "source" in p}


def locked_crate(tools, package):
    name = f"{package['name']}-{package['version']}"
    archives = list(tools.out.glob(f"cargo-home/registry/cache/*/{name}.crate"))
    if len(archives) != 1:
        sys.exit(f"expected one cached {name}.crate under {tools.out}/cargo-home")
    if sha256(archives[0]) != package["checksum"]:
        sys.exit(f"{name}.crate does not match Cargo.lock")
    return archives[0]


LICENSE = ("licence", "license", "unlicense")
NOTICE = (*LICENSE, "notice", "copyright", "authors", "reuse.toml", "third_party.md", "third-party-notices")


def notice_members(archive, *extra, declared=None):
    # Some packages bundle separately licensed code several directories deep.
    prefixes = (*NOTICE, *extra)
    for member in archive:
        path = Path(member.name.lower())
        if member.isfile() and (member.name == declared or path.name.startswith(prefixes) or "licenses" in path.parts):
            yield member


def registry_notices(tools, package):
    source = locked_crate(tools, package)
    with tarfile.open(source) as archive:
        info = tomllib.loads(archive.extractfile(f"{source.stem}/Cargo.toml").read().decode())["package"]
        declared = info.pop("license-file", None)
        if declared:
            info["license_file"] = str(Path(declared))
            declared = f"{source.stem}/{info['license_file']}"
        members = notice_members(archive, "copying", "credits", declared=declared)
        texts = {str(Path(m.name).relative_to(source.stem)): archive.extractfile(m).read().decode() for m in members}
        if declared and not texts.get(info["license_file"], "").strip():
            sys.exit(f"missing declared license file: {declared}")
    return info, texts


def local_notices(root):
    # Don't walk a checkout: it can contain unrelated crates and build trees.
    files = {}
    for path in root.iterdir():
        name = path.name.lower()
        stem = path.stem.lower() if path.suffix.lower() in (".md", ".rst", ".txt") else name
        if path.is_file() and (stem in (*NOTICE, "copying", "credits", "third_party")
                               or stem.startswith(("license-", "licence-", "copying-"))):
            files[path.name] = path.read_bytes().decode()
        elif path.is_dir() and name == "licenses":
            for text in path.rglob("*"):
                if text.is_file():
                    files[str(text.relative_to(root))] = text.read_bytes().decode()
    return files


def render(tools, cargo, env, workspace, manifests):
    locked = locked_packages(tomllib.loads((workspace / "Cargo.lock").read_text())["package"])
    local = {}
    directory = cache(local_notices)

    def from_checkout(manifest):
        # Let Cargo resolve workspace inheritance, including relative license-file paths.
        if manifest not in local:
            metadata = json.loads(subprocess.check_output([
                cargo, "metadata", "--no-deps", "--locked", "--offline", "--format-version=1",
                "--manifest-path", manifest], cwd=workspace, env=env))
            for pkg in metadata["packages"]:
                local[Path(pkg["manifest_path"])] = (pkg, Path(metadata["workspace_root"]))
        info, root = local[manifest]
        texts = dict(directory(manifest.parent))
        if manifest.parent != root:
            texts.update({f"workspace/{name}": body for name, body in directory(root).items()})
        if info["license_file"]:
            path = manifest.parent / info["license_file"]
            text = path.read_bytes().decode()
            if not text.strip():
                sys.exit(f"empty declared license file: {path}")
            texts[f"license-file/{path.name}"] = text
        return info, texts

    packages = []
    for key, manifest in manifests.items():
        if key.startswith("registry+"):
            if key not in locked:
                sys.exit(f"missing registry package in Cargo.lock: {key}")
            package = locked[key]
            info, texts = registry_notices(tools, package)
            origin = f"registry SHA-256: {package['checksum']}"
        else:
            info, texts = from_checkout(manifest)
            origin = "git" if key.startswith("git+") else "path"
        packages.append((f"{info['name']} {info['version']} ({origin})", info, texts))

    lines = ["WebSandbox — additional baked crates (target libraries and WASI macros)",
             "Review before redistribution, including file-level credits and source obligations.",
             "These notices do not cover the compiler, SDK or book content."]
    bodies = {}
    for label, info, texts in sorted(packages, key=lambda entry: entry[0]):
        lines.extend(("", f"=== {label} ==="))
        license_file = info.get("license_file")
        if info.get("license"):
            lines.append(f"License: {info['license']}")
        if license_file:
            lines.append(f"License file: {Path(license_file).name}")
        issues = []
        if not info.get("license") and not license_file:
            issues.append("no license declared")
        if not license_file and not any(
                body.strip() and (Path(name).name.lower().startswith((*LICENSE, "copying"))
                                  or "licenses" in Path(name.lower()).parts)
                for name, body in texts.items()):
            issues.append("no license text found")
        if issues:
            warning = f"Review {label}: {', '.join(issues)}"
            print(warning, file=sys.stderr)
            lines.append(warning)
        for name, body in sorted(texts.items()):
            number = bodies.setdefault(body, len(bodies) + 1)
            lines.append(f"[{number}] {name}")
    for body, number in bodies.items():
        lines.extend(("", f"--- [{number}] ---", "", body))
    return "\n".join(lines) + "\n"

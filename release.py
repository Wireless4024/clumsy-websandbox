"""Build or pack local WebSandbox candidates. This does not publish a release."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from crates import MACRO_TARGET
from toolchain import HOST, RECIPES, ROOT, TARGET, Toolchain, bootstrap_config, phase, run, sha256

WILD_LICENSES = ("LICENSE-MIT", "LICENSE-APACHE")


def check_recipe(tools):
    if not tools.receipt.is_file():
        sys.exit(f"missing {tools.receipt}; build a fresh toolchain before packing")
    recorded = json.loads(tools.receipt.read_text())
    if recorded != tools.recipe_hashes():
        sys.exit(f"recipe inputs do not match the retained {tools.nightly} build")
    tools.cargo()
    if (tools.out / "rust/bootstrap.toml").read_text() != bootstrap_config(tools.recipe, tools.sdk):
        sys.exit(f"retained Rust bootstrap configuration does not match {tools.nightly}")
    # Pack reads these upstream files directly. A matching HEAD alone says
    # nothing about local edits to the runtime, the decoder lock or licenses.
    for key, directory, pristine in (
        ("rust", "rust", ()),
        ("wild", "wild", ("Cargo.lock", *WILD_LICENSES)),
        ("browser_kernel", "browser-kernel", (".",)),
    ):
        git = ["git", "-C", tools.out / directory]
        revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        if revision != tools.pins[key]:
            sys.exit(f"{directory} checkout does not match {tools.nightly}")
        if key in ("rust", "wild"):
            run(*git, "apply", "--reverse", "--check", tools.recipe / f"{key}.patch")
        if pristine:
            run(*git, "diff", "--exit-code", "--name-only", "HEAD", "--", *pristine)
    return recorded


def host_files(tools, recipe):
    for name in ("bake.py", "crates.py", "wasm_macros.py", "toolchain.py",
                 "tests/serve.py", "tests/book.cjs", "tests/browser.html"):
        yield ROOT / name, name
    yield recipe, (tools.recipe / "recipe.toml").relative_to(ROOT)
    for name in ("run.js", "node-host.js", "kernel.js", "thread-worker.js", "fs.js", "package.json", "LICENSE"):
        path = tools.kernel / name
        yield path, path.relative_to(ROOT)

    # rustlib/src and rustlib/rustc-src link to the compiler checkout. Only
    # these three sysroots participate in a bake. The threaded host built rustc.wasm.
    stage = tools.stage1
    for path in (stage / "bin/rustc", *sorted((stage / "lib").glob("libLLVM*.so*")),
                 *(stage / "lib/rustlib" / target for target in (HOST, TARGET, MACRO_TARGET))):
        yield path, path.relative_to(ROOT)


def browser_files(tools, work, jobs):
    # Always stage from current SDK sources and the same compiler. A developer's
    # existing build/sdk and build/payloads outputs may belong to another build.
    preset = work / "plain.toml"
    preset.write_text(f'nightly = "{tools.nightly}"\n')
    sdk = work / "sdk"
    plain = work / "plain"
    run(sys.executable, "-I", "-B", ROOT / "sdk.py", tools.nightly, "-o", sdk)
    run(sys.executable, "-I", "-B", ROOT / "bake.py", preset, "-j", str(jobs), "-o", plain)
    base = json.loads((plain / "manifest.json").read_text())["id"]
    (sdk / "base.json").write_text(json.dumps(base) + "\n")
    files = [(preset, "presets/plain.toml"), (sdk, f"build/sdk/{tools.nightly}"), (plain, "build/payloads/plain")]
    for name in ("mdbook.py", "check_pages.py", "mdbook/editor.js", "mdbook/run-snippets.js", "mdbook/run-snippets.css"):
        files.append((ROOT / name, name))
    return base, files


def notices(tools, kind, notice):
    dest = Path("licenses") / kind
    yield notice, dest / notice.name
    for name in ("LICENSE-MIT", "LICENSE-APACHE", "NOTICE.md", "THIRD_PARTY.md"):
        yield ROOT / name, dest / name
    # x.py install generates the copyright inventory for the patched compiler,
    # including the dependency texts, not just Rust's two top-level licenses.
    rust = tools.out / "rust/dist/share/doc/rustc"
    for name in ("COPYRIGHT.html", "COPYRIGHT-library.html", "licenses"):
        yield rust / name, dest / "rust" / name
    if kind == "browser":
        for name in WILD_LICENSES:
            yield tools.out / "wild" / name, dest / "wild" / name


def archive(path, files, jobs):
    def member(info):
        if not (info.isfile() or info.isdir() or info.islnk()):
            sys.exit(f"unexpected link or special file: {info.name}")
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    # Stream one archive at a time. Tar preserves the hard-linked LLVM library
    # in the host sysroot without copying it into a second staging tree.
    with subprocess.Popen(["zstd", "-q", "-9", f"-T{jobs}", "-o", path], stdin=subprocess.PIPE) as zstd:
        with tarfile.open(mode="w|", fileobj=zstd.stdin) as tar:
            for source, dest in files:
                tar.add(source, arcname=Path("websandbox") / dest, filter=member)
            size = sum(m.size for m in tar.getmembers())
    if zstd.returncode:
        sys.exit(f"zstd failed packing {path.name}: exit {zstd.returncode}")
    stored = path.stat().st_size
    print(f"{path.name}: {size:,} → {stored:,} bytes")
    return {"size": size, "stored": stored, "sha256": sha256(path)}


def pack(tools, work, jobs):
    phase("Stage SDK and bake plain Rust")
    inputs = check_recipe(tools)
    base, browser = browser_files(tools, work, jobs)
    phase("Package archives")
    recipe = work / "recipe.toml"
    recipe.write_text(f'base = "{base}"\n' + (tools.recipe / "recipe.toml").read_text())
    dist = work / "dist"
    dist.mkdir()
    notice = dist / "THIRD-PARTY-NOTICES.txt"
    notice.write_text((ROOT / "THIRD_PARTY.md").read_text() + "\n" + (ROOT / "NOTICE.md").read_text())
    assets = {}
    for kind, name, files in (("host", "websandbox-toolchain-linux-x86_64.tar.zst", host_files(tools, recipe)),
                              ("browser", "websandbox-browser.tar.zst", browser)):
        assets[name] = archive(dist / name, [*files, *notices(tools, kind, notice)], jobs)
    manifest = dist / "manifest.json"
    manifest.write_text(json.dumps({
        "format": 1, "nightly": tools.nightly, "host": HOST, "target": TARGET,
        "recipe": tools.pins, "base": base, "archives": assets,
        "recipe_sha256": inputs,
    }, sort_keys=True, indent=2) + "\n")
    with (dist / "SHA256SUMS").open("w") as sums:
        for name, asset in assets.items():
            print(asset["sha256"], name, sep="  ", file=sums)
        for path in (manifest, notice):
            print(sha256(path), path.name, sep="  ", file=sums)
    return dist


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build", "pack"],
                        help="build a fresh toolchain and pack it, or pack an existing build")
    parser.add_argument("nightly", choices=sorted(RECIPES))
    parser.add_argument("-o", "--output", type=Path, default=ROOT / "dist", help="new directory (default: dist)")
    parser.add_argument("-j", "--jobs", default=8, type=int)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("jobs must be positive")
    if args.output.exists():
        parser.error(f"{args.output} already exists; choose a new directory")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        if args.command == "build":
            run(sys.executable, "-I", "-B", ROOT / "toolchain.py", args.nightly, "-j", str(args.jobs))
        pack(Toolchain(args.nightly), Path(tmp), args.jobs).rename(args.output)
    print(f"Local candidate ready: {args.output}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

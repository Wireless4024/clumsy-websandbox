"""Build, pack or compare a WebSandbox pair with the recipe's binary review."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notices
from crates import MACRO_TARGET
from toolchain import HOST, RECIPES, ROOT, TARGET, Toolchain, bootstrap_config, phase, run, sha256

HOST_KIT = "websandbox-toolchain-linux-x86_64.tar.zst"
BROWSER_KIT = "websandbox-browser.tar.zst"
NOTICE = "THIRD-PARTY-NOTICES.txt"
ASSETS = (HOST_KIT, BROWSER_KIT, NOTICE, "manifest.json", "SHA256SUMS")
PENDING = ["Check both kits against the reviewed contents before redistribution."]


def check_recipe(tools):
    if not tools.receipt.is_file():
        sys.exit(f"missing {tools.receipt}; build a fresh toolchain before packing")
    recorded = json.loads(tools.receipt.read_text())
    if recorded != tools.recipe_hashes():
        sys.exit(f"recipe inputs do not match the retained {tools.nightly} build")
    tools.cargo()
    if (tools.out / "rust/bootstrap.toml").read_text() != bootstrap_config(tools):
        sys.exit(f"retained Rust bootstrap configuration does not match {tools.nightly}")
    # Pack reads these upstream files directly. A matching HEAD alone says
    # nothing about local edits to the runtime, the decoder lock or licenses.
    for key, directory, pristine in (
        ("rust", "rust", ()),
        ("wild", "wild", ("Cargo.lock", "Cargo.toml", "*/Cargo.toml", "LICENSE-MIT", "LICENSE-APACHE", "REUSE.toml")),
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


def native_paths(tools):
    stage = tools.stage1
    return [stage / "bin/rustc", *sorted((stage / "lib").glob("libLLVM*.so*")),
            stage / "lib/rustlib" / HOST]


def audit_elf(path, tools):
    info = subprocess.check_output(["readelf", "-Wdn", path], text=True, env=dict(os.environ, LC_ALL="C"))
    needed = set(re.findall(r"\(NEEDED\).*?\[(.*?)\]", info))
    allowed = {"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1",
               "ld-linux-x86-64.so.2", "libz.so.1"}
    allowed.update(p.name for p in (tools.stage1 / "lib").glob("libLLVM*.so*"))
    if unexpected := needed - allowed:
        sys.exit(f"{path}: unexpected native dependencies: {sorted(unexpected)}")

    # A clean NEEDED list doesn't rule out static libstdc++, libsupc++ or
    # GCC startup objects. Require the selected inputs from this exact link.
    match = re.search(r"Build ID: ([0-9a-f]+)", info)
    if not match or not (trace := tools.clang / "links" / f"{match[1]}.json").is_file():
        sys.exit(f"{path}: missing native link trace")
    link = json.loads(trace.read_text())
    inputs = set()
    for line in link["inputs"]:
        # LLD prints archive(member) only for members actually pulled in.
        source = line.rsplit("(", 1)[0] if line.endswith(")") else line
        source = Path(os.path.normpath(source))
        if re.match(r"lib(gcc|stdc\+\+|supc\+\+|iberty|atomic|gomp|quadmath)|crt(begin|end)", source.name):
            sys.exit(f"{path}: GNU runtime input: {line}")
        inputs.add(source)
    resource = tools.clang / "lib/clang/22/lib/linux"
    required = {resource / f"clang_rt.crt{part}-x86_64.o" for part in ("begin", "end")}
    if path.name.startswith("libLLVM"):
        required.add(tools.clang / "lib/libc++.a")
    if missing := required - inputs:
        sys.exit(f"{path}: missing LLVM runtime inputs: {sorted(map(str, missing))}")
    runtimes = sorted(p.name for p in inputs if p.name.endswith(".a") and not p.name.startswith(("libLLVM", "liblld")))
    defined = audit_symbols(path)
    print(f"Native {path.name} ({match[1]}): {sorted(needed)}; compiler-rt CRT; archives {runtimes}")
    markers = {}
    for name, record in link["startup"].items():
        print(f"  glibc input {name}; file SHA-256 {record['sha256']}")
        if "symbols" not in record:
            continue
        # Stripped helpers can lack .symtab. Only an explicit discard by
        # LLD proves removal; an absent output symbol alone proves nothing.
        for symbol in ("_IO_stdin_used", "_dl_relocate_static_pie"):
            origin = record["symbols"].get(symbol)
            if origin is None:
                status = "not defined"
            elif origin["discarded"]:
                status = f"{origin['section']}: discarded by LLD"
            else:
                status = defined.get(symbol, "retention unknown (no output definition or discard record)")
            markers[f"{name}:{symbol}"] = status
            print(f"    {symbol} ({name}): {status}")
    return {"build_id": match[1], "needed": sorted(needed), "archives": runtimes,
            "startup": {name: record["sha256"] for name, record in link["startup"].items()},
            "markers": markers}


def audit_symbols(path):
    # Check the archives too: std's rlibs and native libunwind are shipped
    # directly. Look at symbols, not compiler version strings or gcc-ld paths.
    gcc = re.compile(rb"\bcrtstuff\.c\b|__gcclibcxx_demangle_callback|__gnu_cxx|@(?:GLIBCXX|GCC|CXXABI)_\d")
    defined = {}
    with subprocess.Popen(["readelf", "-Ws", path], stdout=subprocess.PIPE) as reader:
        for line in reader.stdout:
            if match := gcc.search(line):
                sys.exit(f"{path}: GNU runtime symbol: {match[0].decode()}")
            if line.endswith((b" _IO_stdin_used\n", b" _dl_relocate_static_pie\n")):
                fields = line.decode().split()
                if len(fields) == 8 and fields[6].isdigit():
                    defined[fields[7]] = f"retained at 0x{fields[1]} ({fields[2]} bytes, section {fields[6]})"
        if reader.wait():
            sys.exit(f"{path}: cannot inspect native symbols")
    return defined


def audit_native(tools):
    seen = set()
    native = {}
    for root in native_paths(tools):
        # Select the same name for hard-linked gcc-ld wrappers on every filesystem.
        for path in sorted(root.rglob("*")) if root.is_dir() else [root]:
            if not path.is_file():
                continue
            stat = path.stat()
            identity = (stat.st_dev, stat.st_ino)
            if identity in seen:
                continue
            seen.add(identity)
            with path.open("rb") as f:
                magic = f.read(8)
            if magic.startswith(b"\x7fELF"):
                if path.name in native:
                    sys.exit(f"ambiguous native executable: {path.name}")
                native[path.name] = audit_elf(path, tools)
            elif magic == b"!<arch>\n":
                if path.suffix != ".rlib" and path.name != "libunwind.a":
                    sys.exit(f"{path}: unexpected native archive")
                audit_symbols(path)
    return native


def host_files(tools, recipe):
    for name in ("bake.py", "crates.py", "crate_notices.py", "wasm_macros.py", "toolchain.py",
                 "tests/serve.py", "tests/book.cjs", "tests/browser.html"):
        yield ROOT / name, name
    yield recipe, (tools.recipe / "recipe.toml").relative_to(ROOT)
    for name in ("run.js", "node-host.js", "kernel.js", "thread-worker.js", "fs.js", "package.json", "LICENSE"):
        path = tools.kernel / name
        yield path, path.relative_to(ROOT)

    # rustlib/src and rustlib/rustc-src link to the compiler checkout. Only
    # these three sysroots participate in a bake. The threaded host built rustc.wasm.
    for path in (*native_paths(tools), *(tools.stage1 / "lib/rustlib" / t for t in (TARGET, MACRO_TARGET))):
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
    # A source SDK carries the notices itself. The archive installs them next
    # to the host notices, outside the SDK's executable assets.
    (sdk / "licenses").rename(work / "browser")
    for name in ("mdbook.py", "check_pages.py", "mdbook/editor.js", "mdbook/run-snippets.js", "mdbook/run-snippets.css"):
        files.append((ROOT / name, name))
    return base, files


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
    digest = sha256(path)
    print(f"{path.name}: {size:,} → {stored:,} bytes; SHA-256 {digest}")
    return {"size": size, "stored": stored, "sha256": digest}


def pack(tools, work, jobs):
    phase("Stage SDK and bake plain Rust")
    inputs = check_recipe(tools)
    native = audit_native(tools)
    base, browser = browser_files(tools, work, jobs)
    phase("Package archives")
    recipe = work / "recipe.toml"
    recipe.write_text(f'base = "{base}"\n' + (tools.recipe / "recipe.toml").read_text())
    dist = work / "dist"
    dist.mkdir()
    hashes = {"host": notices.stage(tools, "host", work / "host"),
              "browser": json.loads((work / "sdk/notices.json").read_text())}
    notice = dist / NOTICE
    notice.write_bytes((work / "browser" / notice.name).read_bytes())
    assets = {}
    for kind, name, files in (("host", HOST_KIT, host_files(tools, recipe)), ("browser", BROWSER_KIT, browser)):
        licenses = work / kind
        assets[name] = archive(dist / name, [*files, (licenses, f"licenses/{kind}")], jobs)
        assets[name]["notices"] = hashes[kind]
    write_metadata(dist, {
        "format": 2, "nightly": tools.nightly, "host": HOST, "target": TARGET,
        "recipe": tools.pins, "base": base, "archives": assets,
        "recipe_sha256": inputs, "native": native, "redistribution_pending": PENDING,
    })
    return dist


def file_hashes(manifest, digest):
    archives = manifest["archives"]
    hashes = {name: archives[name]["sha256"] for name in (HOST_KIT, BROWSER_KIT)}
    hashes["manifest.json"] = digest
    hashes[NOTICE] = archives[BROWSER_KIT]["notices"][NOTICE]
    if archives[HOST_KIT]["notices"][NOTICE] != hashes[NOTICE]:
        sys.exit("host and browser disagree on the notice attachment")
    return hashes


def checksum_bytes(hashes):
    return "".join(f"{value}  {name}\n" for name, value in hashes.items()).encode()


def write_metadata(dist, manifest):
    data = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    hashes = file_hashes(manifest, hashlib.sha256(data).hexdigest())
    sums = checksum_bytes(hashes)
    (dist / "manifest.json").write_bytes(data)
    (dist / "SHA256SUMS").write_bytes(sums)
    return hashes | {"SHA256SUMS": hashlib.sha256(sums).hexdigest()}


def contents(path, kind):
    """Fingerprint what tar installs, not the compressor, member order or mtimes."""
    directories = {}
    licenses = {}
    size = 0
    prefix = f"licenses/{kind}/"
    with subprocess.Popen(["zstd", "-qdc", path], stdout=subprocess.PIPE) as reader:
        with tarfile.open(fileobj=reader.stdout, mode="r|") as tar:
            for member in tar:
                name = member.name.removeprefix("websandbox/")
                if name == member.name or any(part in ("", ".", "..") for part in name.split("/")):
                    sys.exit(f"{path.name}: unexpected path {member.name}")
                folder, _, leaf = name.rpartition("/")
                entries = directories.setdefault(folder or ".", {})
                if leaf in entries:
                    sys.exit(f"{path.name}: duplicate member {name}")
                if member.isfile():
                    digest = hashlib.file_digest(tar.extractfile(member), "sha256").hexdigest()
                    entries[leaf] = ["file", member.mode, digest]
                    if name.startswith(prefix):
                        licenses[name[len(prefix):]] = digest
                elif member.isdir():
                    entries[leaf] = ["directory", member.mode]
                elif member.islnk():
                    entries[leaf] = ["hardlink", member.mode, member.linkname]
                else:
                    sys.exit(f"{path.name}: unexpected link or special file {name}")
                size += member.size
        # Let zstd finish checking the frame even when tar stopped at its end marker.
        if reader.stdout.read().strip(b"\0") or reader.wait():
            sys.exit(f"{path.name}: invalid compressed archive")
    groups = {folder: hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()
              for folder, entries in directories.items()}
    return groups, licenses, size


def review(tools, dist):
    """Check fresh builder output against an independent, checked-in baseline."""
    if {p.name for p in dist.iterdir()} != set(ASSETS):
        sys.exit("expected just the five candidate files")
    inventory = notices.inventory(tools)
    raw = (dist / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    if (manifest["format"] != 2 or manifest["nightly"] != tools.nightly or manifest["recipe"] != tools.pins
            or manifest["recipe_sha256"] != inventory["recipe"] or manifest["host"] != HOST
            or manifest["target"] != TARGET or set(manifest["archives"]) != {HOST_KIT, BROWSER_KIT}
            or manifest["redistribution_pending"] != PENDING or "release" in manifest):
        sys.exit("expected a fresh candidate for the reviewed recipe")
    hashes = file_hashes(manifest, hashlib.sha256(raw).hexdigest())
    if (dist / "SHA256SUMS").read_bytes() != checksum_bytes(hashes) or sha256(dist / NOTICE) != hashes[NOTICE]:
        sys.exit("candidate checksums or notice attachment do not match the manifest")

    baseline = tools.recipe / "review.toml"
    if not baseline.is_file():
        sys.exit(f"{tools.nightly}: no binary review; expected {baseline}")
    record = baseline.read_bytes()
    approved = tomllib.loads(record.decode())
    changes = []

    def compare(section, actual):
        expected = approved[section]
        for key in sorted(actual.keys() | expected.keys()):
            if key not in actual or key not in expected or actual[key] != expected[key]:
                changes.append(f"{section}: {key} = {json.dumps(actual.get(key), sort_keys=True)}")

    if manifest["base"] != approved["base"]:
        changes.append(f"plain payload: {manifest['base']}")
    compare("native", manifest["native"])
    for kind, name in (("host", HOST_KIT), ("browser", BROWSER_KIT)):
        path = dist / name
        entry = manifest["archives"][name]
        if path.stat().st_size != entry["stored"] or sha256(path) != hashes[name]:
            sys.exit(f"{name}: does not match the candidate manifest")
        groups, licenses, size = contents(path, kind)
        if size != entry["size"] or licenses != entry["notices"]:
            sys.exit(f"{name}: unpacked size or notices do not match the candidate manifest")
        if not (inventory["common"] | inventory[kind]).items() <= licenses.items():
            sys.exit(f"{kind} notice inventory changed")
        compare(kind, groups)
    if changes:
        sys.exit(f"Review changed contents against {baseline}:\n" + "\n".join(changes))
    print(f"Both kits match {baseline}")
    return manifest, hashlib.sha256(record).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("build", "build and pack a fresh toolchain"), ("pack", "pack an existing build")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("nightly", choices=sorted(RECIPES))
        command.add_argument("-o", "--output", type=Path, default=ROOT / "dist", help="new directory (default: dist)")
        command.add_argument("-j", "--jobs", default=8, type=int)
    command = commands.add_parser("review", help="compare a local candidate without modifying it")
    command.add_argument("nightly", choices=sorted(RECIPES))
    command.add_argument("candidate", type=Path)
    args = parser.parse_args()
    tools = Toolchain(args.nightly)
    if args.command == "review":
        review(tools, args.candidate)
        return
    if args.jobs < 1:
        parser.error("jobs must be positive")
    if args.output.exists():
        parser.error(f"{args.output} already exists; choose a new directory")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        if args.command == "build":
            run(sys.executable, "-I", "-B", ROOT / "toolchain.py", args.nightly, "-j", str(args.jobs))
        pack(tools, Path(tmp), args.jobs).rename(args.output)
    print(f"Local files ready: {args.output}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

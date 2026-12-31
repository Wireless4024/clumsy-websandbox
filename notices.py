"""Collect the WebSandbox binary notices offline from the pinned build."""

from html import escape
import json
import shutil
import subprocess
import sys
import tarfile
import tomllib

from crate_notices import locked_crate, locked_packages, notice_members
from toolchain import ROOT, WASI, sha256, wild_command


def inventory(tools):
    review = tomllib.loads((tools.recipe / "notices.toml").read_text())
    if tools.recipe_hashes() != review["recipe"]:
        sys.exit(f"{tools.nightly}: recipe changed; review the binary notices")
    return review


def wild_notices(tools, packages, dest):
    wild = tools.out / "wild"
    dest.mkdir()
    for name in ("LICENSE-MIT", "LICENSE-APACHE", "REUSE.toml"):
        shutil.copyfile(wild / name, dest / name)

    # Cargo.lock also contains dev dependencies and other targets. Resolve the
    # actual linker build, without rebuilding or fetching any new packages.
    tools.configure()
    command, env = wild_command(tools, tools.cargo())
    graph = json.loads(subprocess.check_output(
        [*command, "--offline", "-Zunstable-options", "--unit-graph"], cwd=wild, env=env))
    locked = locked_packages(packages)
    units = sorted((u["pkg_id"], sorted(u["features"])) for u in graph["units"]
                   if u["platform"] == WASI and u["mode"] == "build")
    summary = [f"Wild target units ({WASI})", f"https://github.com/wild-linker/wild/tree/{tools.pins['wild']}",
               "See REUSE.toml for the workspace copyright and terms.", ""]
    with (dest / "dependencies.txt").open("w") as texts:
        for key, features in units:
            if key.startswith("path+"):
                summary.append(f"Workspace: {key.rsplit('/', 1)[1]}  {', '.join(features)}".rstrip())
                continue
            if key not in locked:
                sys.exit(f"unrecognized Wild dependency: {key}")
            package = locked[key]
            source = locked_crate(tools, package)
            name = source.stem
            with tarfile.open(source) as archive:
                metadata = tomllib.loads(archive.extractfile(f"{name}/Cargo.toml").read().decode())["package"]
                label = f"{name}  {metadata['license']}"
                summary.append(f"{label}  {', '.join(features)}".rstrip())
                print(f"=== {label} ===", file=texts)
                print(f"https://crates.io/crates/{package['name']}/{package['version']}", file=texts)
                print(f"SHA-256: {package['checksum']}", file=texts)
                if package["name"] == "colored":
                    # MPL 2.0 §3.2: supply the exact, unmodified Source Code Form.
                    shutil.copyfile(source, dest / source.name)
                    print(f"MPL-2.0 source: {source.name} alongside this file (tar.gz).", file=texts)
                if package["name"] in ("symbolic-common", "symbolic-demangle"):
                    # Neither crate includes its own MIT license. The vendored
                    # Swift and MSVC demanglers aren't enabled in this graph.
                    print("See symbolic.txt for the repository MIT license.\n", file=texts)
                    continue
                files = list(notice_members(archive))
                if not files:
                    sys.exit(f"missing Wild dependency notices for {name}")
                for member in files:
                    print(f"\n--- {member.name}\n", file=texts)
                    print(archive.extractfile(member).read().decode(), file=texts)
    (dest / "packages.txt").write_text("\n".join(summary) + "\n")


def collect(tools, kind, dest, packages=None, sdk=None):
    rust = tools.out / "rust"
    llvm = rust / "src/llvm-project"
    extra = tools.recipe / "notices"

    def copy(source, name):
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)

    copy(tools.kernel / "LICENSE", "browser-kernel/LICENSE.txt")
    docs = rust / "dist/share/doc/rustc"
    for name in ("COPYRIGHT.html", "COPYRIGHT-library.html"):
        copy(docs / name, f"rust/{name}")
    shutil.copytree(docs / "licenses", dest / "rust/licenses")
    for name in ("compiler-builtins/LICENSE.txt", "compiler-builtins/libm/LICENSE.txt",
                 "backtrace/LICENSE-MIT", "hashbrown/LICENSE-MIT", "stdarch/LICENSE-MIT",
                 "portable-simd/LICENSE-MIT"):
        copy(rust / "library" / name, f"rust/library/{name}")
    # Rust's inventories include package licenses, not every source header.
    copy(extra / "rust-files.txt", "rust/file-notices.txt")

    # These upstream texts are identical at the Rust and WASI SDK LLVM pins.
    # The WASI SDK binary tarball itself doesn't carry them.
    for name in ("compiler-rt/LICENSE.TXT", "compiler-rt/CREDITS.TXT", "libunwind/LICENSE.TXT"):
        copy(llvm / name, f"wasi/{name}")
    copy(extra / "wasi-libc.txt", "wasi/wasi-libc.txt")
    if kind == "host":
        revision = subprocess.check_output(["git", "-C", rust, "rev-parse", "HEAD:src/llvm-project"],
                                           text=True).strip()
        if revision != subprocess.check_output(["git", "-C", llvm, "rev-parse", "HEAD"], text=True).strip():
            sys.exit("LLVM submodule does not match the Rust recipe")
        for name in ("llvm/LICENSE.TXT", "lld/LICENSE.TXT", "clang/LICENSE.TXT",
                     "libcxx/LICENSE.TXT", "libcxx/CREDITS.TXT", "libcxxabi/LICENSE.TXT",
                     "libcxxabi/CREDITS.TXT", "llvm/lib/Support/BLAKE3/LICENSE",
                     "llvm/lib/Support/COPYRIGHT.regex", "llvm/include/llvm/Support/LICENSE.TXT"):
            copy(llvm / name, name)
        copy(extra / "llvm-support.txt", "llvm/support.txt")
        copy(extra / "llvm-runtimes.txt", "llvm/runtimes.txt")
        copy(extra / "LGPL-2.1.txt", "glibc/LGPL-2.1.txt")
    else:
        wild_notices(tools, packages, dest / "wild")
        copy(extra / "symbolic.txt", "wild/symbolic.txt")
        copy(sdk / "ZSTD-LICENSE.txt", "zstd/LICENSE.txt")


def checksums(directory):
    return {p.relative_to(directory).as_posix(): sha256(p) for p in sorted(directory.rglob("*")) if p.is_file()}


def stage(tools, kind, dest, packages=None, sdk=None):
    review = inventory(tools)
    collect(tools, kind, dest, packages, sdk)
    expected = review["common"] | review[kind]
    actual = checksums(dest)
    if expected != actual:
        changed = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
        sys.exit(f"{kind} attribution changed; review {', '.join(changed)} against {tools.recipe}/notices.toml")

    for name in ("LICENSE-MIT", "LICENSE-APACHE", "NOTICE.md", "THIRD_PARTY.md"):
        shutil.copyfile(ROOT / name, dest / name)
        actual[name] = sha256(dest / name)
    notice = dest / "THIRD-PARTY-NOTICES.txt"
    notice.write_text(f"WebSandbox {tools.nightly} — host and browser archives\n"
                      "Keep the corresponding licenses/host or licenses/browser directory with each archive.\n"
                      "Open index.html there for the full license texts and dependency notices.\n\n"
                      + (dest / "THIRD_PARTY.md").read_text() + "\n" + (dest / "NOTICE.md").read_text())
    actual[notice.name] = sha256(notice)
    links = [f'<li><a href="{escape(name)}">{escape(name)}</a></li>' for name in sorted(actual)]
    glibc = ""
    if kind == "host":
        glibc = ('<p>The Linux tools use the system GNU C Library (glibc). The library and its use are covered by '
                 'the <a href="glibc/LGPL-2.1.txt">GNU Lesser General Public License, version 2.1 or later</a>.</p>')
    (dest / "index.html").write_text(f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><title>WebSandbox third-party licenses</title>
<h1>WebSandbox third-party licenses</h1>
<p>{escape(tools.nightly)} · {kind}. <a href="{notice.name}">Sources, credits and modifications</a>.</p>
{glibc}
<p>These notices cover WebSandbox, not additional crates or book content.</p>
<ul>''' + "\n".join(links) + "</ul></html>\n")
    actual["index.html"] = sha256(dest / "index.html")
    return actual

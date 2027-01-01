"""Exercise a trusted release pair with only the extracted tools and a locked Wild workspace."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def check(work, dist, workspace):
    def run(*args):
        subprocess.run(args, cwd=work, check=True)

    def python(script, *args):
        return [sys.executable, "-I", "-B", f"websandbox/{script}", *args]

    def rejects(message, *args):
        result = subprocess.run(args, cwd=work, capture_output=True, text=True)
        if not result.returncode or message not in result.stderr:
            sys.exit(f"expected {message!r}, got exit {result.returncode}: {result.stderr}")

    kit = work / "websandbox"
    archives = json.loads((dist / "manifest.json").read_text())["archives"]

    def check_notices(root, kind, archive):
        expected = archives[archive]["notices"]
        required = {"LICENSE-APACHE", "LICENSE-MIT", "NOTICE.md", "THIRD-PARTY-NOTICES.txt", "index.html",
                    "browser-kernel/LICENSE.txt", "rust/COPYRIGHT.html", "rust/COPYRIGHT-library.html",
                    "rust/file-notices.txt", "wasi/wasi-libc.txt", "wasi/libunwind/LICENSE.TXT"}
        if kind == "browser":
            required.update(("wild/dependencies.txt", "wild/packages.txt", "wild/symbolic.txt", "zstd/LICENSE.txt"))
            if not any(name.startswith("wild/colored-") and name.endswith(".crate") for name in expected):
                sys.exit("missing colored MPL-2.0 source")
        else:
            required.update(("glibc/LGPL-2.1.txt", "llvm/LICENSE.TXT", "lld/LICENSE.TXT", "libcxx/LICENSE.TXT",
                             "libcxxabi/LICENSE.TXT", "wasi/compiler-rt/LICENSE.TXT"))
        if missing := required - expected.keys():
            sys.exit(f"{archive}: missing notice entries {missing}")
        index = (root / "index.html").read_text()
        for name, digest in expected.items():
            path = root / name
            if not path.stat().st_size or (name != "index.html" and f'href="{name}"' not in index):
                sys.exit(f"{path}: empty or not linked from the notice index")
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    sys.exit(f"{root / name}: wrong digest")
        notice = "THIRD-PARTY-NOTICES.txt"
        if (root / notice).read_bytes() != (dist / notice).read_bytes():
            sys.exit(f"{root}: notice differs from the release attachment")

    presets = Path(__file__).resolve().parents[1] / "presets"
    browser = "websandbox-browser.tar.zst"
    host = "websandbox-toolchain-linux-x86_64.tar.zst"
    run("tar", "-xf", dist / browser)
    licenses = kit / "licenses/browser"
    check_notices(licenses, "browser", browser)
    book = work / "book"
    (book / "src").mkdir(parents=True)
    (book / "book.toml").write_text('[book]\ntitle = "Release check"\n')
    (book / "src/SUMMARY.md").write_text("# Summary\n\n- [Example](example.md)\n")
    page = book / "src/example.md"
    page.write_text('# Example\n\n```rust,runnable\nfn main() { assert_eq!(6 * 7, 42); }\n```\n')
    # The browser archive alone can build the plain book.
    run(*python("mdbook.py", "book", "websandbox/presets/plain.toml", "-o", "plain"))
    for name in ("websandbox.d.ts", "plugin.d.ts"):
        if not (work / "plain/websandbox/sdk" / name).stat().st_size:
            sys.exit(f"empty browser declaration: {name}")
    plain = work / "plain/websandbox/licenses"
    check_notices(plain / "browser", "browser", browser)
    links = (plain / "index.html").read_text()
    if 'href="browser/index.html"' not in links or "CRATE-NOTICES" in links:
        sys.exit("wrong license index for plain Rust")
    run("tar", "-xf", dist / host)
    check_notices(kit / "licenses/host", "host", host)
    run(*python("tests/serve.py", "--book", "plain", "--test"))

    preset = presets / "linker-utils.toml"
    run(*python("bake.py", preset, "--workspace", workspace, "-j", "4"))
    # Exercise the procedural macro in the browser, not just at bake time.
    example = preset.with_suffix(".rs").read_text()
    page.write_text(f'# Example\n\n```rust,runnable\n{example}\nfn main() {{ assert_eq!(answer(41), 42); }}\n```\n')
    run(*python("mdbook.py", "book", preset, "-o", "site", "--pages"))
    site = work / "site/websandbox"
    check_notices(site / "licenses/browser", "browser", browser)
    links = (site / "licenses/index.html").read_text()
    if 'href="browser/index.html"' not in links or 'href="../payload/CRATE-NOTICES.txt"' not in links:
        sys.exit("missing browser or baked crate notice link")
    baked = kit / "build/payloads/linker-utils/CRATE-NOTICES.txt"
    text = (site / "payload/CRATE-NOTICES.txt").read_text()
    if (text != baked.read_text() or str(workspace) in text or "websandbox-macros" in text
            or not all(s in text for s in ("=== linker-utils 0.11.0", "=== paste 1.0.15", "=== memchr 2.8.3",
                                           "Copyright 2024-2026 Wild Linker Contributors", "Permission is hereby granted"))):
        sys.exit("incorrect baked crate notices")
    run(*python("tests/serve.py", "--book", "site", "--test"))

    baked.write_text("other payload\n")
    rejects("mismatched baked crate notices", *python("mdbook.py", "book", preset, "-o", "wrong"))
    baked.unlink()
    rejects("missing baked crate notices", *python("mdbook.py", "book", preset, "-o", "missing"))
    (licenses / "wild/dependencies.txt").unlink()
    rejects("missing or mismatched WebSandbox license files",
            *python("mdbook.py", "book", "websandbox/presets/plain.toml", "-o", "incomplete"))

    base = kit / "build/payloads/plain/manifest.json"
    manifest = json.loads(base.read_text())
    sdk = kit / "build/sdk" / manifest["nightly"]
    mismatch = "does not match the packaged browser SDK"
    # Test the direct SDK loader on an already published layout, independently
    # of the pairing check that runs when mdBook builds a site.
    for path in (sdk, work / "plain/websandbox/sdk"):
        (path / "base.json").write_text(json.dumps("different build"))
    rejects(mismatch, *python("tests/serve.py", "--book", "plain", "--test"))
    rejects(mismatch, *python("mdbook.py", "book", preset, "-o", "mixed"))
    manifest["programs"].clear()  # Leave the claimed ID unchanged.
    base.write_text(json.dumps(manifest))
    rejects("does not match the packaged toolchain", *python("bake.py", preset, "--workspace", workspace))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("--workspace", required=True, type=Path, help="the recipe's Wild workspace")
    args = parser.parse_args()
    subprocess.run(["sha256sum", "--check", "--strict", "SHA256SUMS"], cwd=args.dist, check=True)
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
        check(Path(tmp), args.dist.resolve(), args.workspace.resolve())
    print("Release extraction, notices, browser runs and mismatch checks passed")

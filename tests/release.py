"""Exercise a trusted release pair with only the extracted tools and a locked Wild workspace."""

import argparse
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
    presets = Path(__file__).resolve().parents[1] / "presets"
    run("tar", "-xf", dist / "websandbox-browser.tar.zst")
    book = work / "book"
    (book / "src").mkdir(parents=True)
    (book / "book.toml").write_text('[book]\ntitle = "Release check"\n')
    (book / "src/SUMMARY.md").write_text("# Summary\n\n- [Example](example.md)\n")
    page = book / "src/example.md"
    page.write_text('# Example\n\n```rust,runnable\nfn main() { assert_eq!(6 * 7, 42); }\n```\n')
    # The browser archive alone can build the plain book.
    run(*python("mdbook.py", "book", "websandbox/presets/plain.toml", "-o", "plain"))
    run("tar", "-xf", dist / "websandbox-toolchain-linux-x86_64.tar.zst")
    run(*python("tests/serve.py", "--book", "plain", "--test"))

    preset = presets / "linker-utils.toml"
    run(*python("bake.py", preset, "--workspace", workspace, "-j", "4"))
    # Exercise the procedural macro in the browser, not just at bake time.
    example = preset.with_suffix(".rs").read_text()
    page.write_text(f'# Example\n\n```rust,runnable\n{example}\nfn main() {{ assert_eq!(answer(41), 42); }}\n```\n')
    run(*python("mdbook.py", "book", preset, "-o", "site", "--pages"))
    run(*python("tests/serve.py", "--book", "site", "--test"))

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
    print("Release extraction, browser runs and mismatch checks passed")

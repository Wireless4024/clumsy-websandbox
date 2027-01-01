"""Build a standalone mdBook site with one WebSandbox SDK and baked preset."""

import argparse
import hashlib
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent
ISOLATION = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
}
BLOBS = "/websandbox/payload/blobs/"
BLOB_CACHE = "public, max-age=31536000, immutable"


def install(site, sdk, licenses, payload, manifest):
    # Keep the adapter out of the author's source tree. Relative URLs also work
    # for nested chapters and when the site is mounted below the origin root.
    if not (site / "index.html").is_file():
        sys.exit("expected mdBook's HTML renderer to produce index.html at the site root")
    for page in site.rglob("*.html"):
        if page == site / "print.html":
            continue
        html = page.read_text()
        # UNFOLD also contains FOLD. The adapter checks actual Rust comments.
        if "language-rust" not in html or ("runnable" not in html and "FOLD" not in html):
            continue
        root = "../" * (len(page.relative_to(site).parts) - 1) + "websandbox/"
        before, end, after = html.partition("</head>")
        if not end:
            sys.exit(f"{page}: expected an HTML head")
        page.write_text(before + f'''<link rel="stylesheet" href="{root}run-snippets.css">
<script type="module" src="{root}run-snippets.js" data-websandbox="{escape(manifest['id'])}"
        data-size="{manifest['stored']}" data-source="{escape(manifest['source'])}"></script>
''' + end + after)

    dest = site / "websandbox"
    shutil.copytree(sdk / "mdbook", dest)
    shutil.copytree(sdk, dest / "sdk", ignore=shutil.ignore_patterns("licenses", "mdbook"))
    browser = dest / "licenses/browser"
    shutil.copytree(licenses, browser)
    expected = json.loads((sdk / "notices.json").read_text())
    actual = {}
    for path in browser.rglob("*"):
        if path.is_file():
            with path.open("rb") as f:
                actual[path.relative_to(browser).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    if "index.html" not in actual or expected != actual:
        sys.exit("missing or mismatched WebSandbox license files; stage the SDK and its notices together")
    shutil.copytree(payload, dest / "payload")
    links = ['<li><a href="browser/index.html">WebSandbox compiler, linker and SDK</a></li>']
    if any(path.startswith("/deps/") for path in manifest["files"]):
        notices = dest / "payload/CRATE-NOTICES.txt"
        if not notices.is_file() or not notices.stat().st_size:
            sys.exit("missing baked crate notices; bake the payload again")
        with notices.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != manifest.get("crate_notices_sha256"):
                sys.exit("mismatched baked crate notices; bake the payload again")
        links.append('<li><a href="../payload/CRATE-NOTICES.txt">Additional baked crates</a></li>')
    (dest / "licenses/index.html").write_text('''<!doctype html>
<html lang="en"><meta charset="utf-8"><title>WebSandbox third-party licenses</title>
<h1>WebSandbox third-party licenses</h1>
<ul>''' + "\n".join(links) + "</ul></html>\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", type=Path, help="directory containing book.toml")
    parser.add_argument("preset", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True, help="new site directory")
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--payload", type=Path)
    parser.add_argument("--pages", action="store_true", help="write Cloudflare Pages headers and check file sizes")
    args = parser.parse_args()
    nightly = tomllib.loads(args.preset.read_text())["nightly"]
    sdk = args.sdk or ROOT / "build/sdk" / nightly
    payload = args.payload or ROOT / "build/payloads" / args.preset.stem
    manifest = json.loads((payload / "manifest.json").read_text())
    if (manifest["nightly"] != nightly or not (sdk / "websandbox.js").is_file()
            or not (sdk / "mdbook/run-snippets.js").is_file()):
        parser.error(f"first stage the {nightly} SDK and bake {args.preset}")
    base = json.loads((sdk / "base.json").read_text())
    if (base is not None or "base" in manifest) and base != manifest.get("base", manifest["id"]):
        parser.error("payload does not match the packaged browser SDK")
    licenses = sdk / "licenses" if base is None else sdk.resolve().parents[2] / "licenses/browser"
    if not licenses.is_dir() or not (sdk / "notices.json").is_file():
        parser.error("stage the SDK and its notices together")
    if args.output.exists():
        parser.error(f"{args.output} already exists; choose a new directory")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        site = Path(tmp) / "site"
        # Leave missing chapters missing, and never send runnable code to the
        # remote Rust Playground. The book keeps its own theme and extra assets.
        env = dict(os.environ, MDBOOK_BUILD__CREATE_MISSING="false",
                   MDBOOK_OUTPUT__HTML__PLAYGROUND__RUNNABLE="false",
                   MDBOOK_OUTPUT__HTML__PLAYGROUND__EDITABLE="false")
        subprocess.run(["mdbook", "build", args.book, "-d", site], env=env, check=True)
        install(site, sdk, licenses, payload, manifest)
        if args.pages:
            with (site / "_headers").open("x") as headers:
                print("/*", file=headers)
                for name, value in ISOLATION.items():
                    print(f"  {name}: {value}", file=headers)
                print(f"{BLOBS}*\n  Cache-Control: {BLOB_CACHE}", file=headers)
            subprocess.run([sys.executable, "-I", "-B", ROOT / "check_pages.py", site], check=True)
        site.rename(args.output)
    print(f"Book ready: {args.output}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))

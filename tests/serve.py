"""Serve a built book or a staged SDK and preset on loopback with browser isolation."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mdbook import BLOB_CACHE, BLOBS, ISOLATION
from toolchain import ROOT, SMOKE


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        for name, value in ISOLATION.items():
            self.send_header(name, value)
        self.send_header("Cache-Control", BLOB_CACHE if self.path.startswith(BLOBS) else "no-store")
        super().end_headers()


def serve(site, port, label, test=None):
    with ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=site)) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        if test:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                return subprocess.run(["node", test, site, url]).returncode
            finally:
                server.shutdown()
                thread.join()
        print(f"Open {url} to test {label}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preset", type=Path, nargs="?")
    parser.add_argument("--book", type=Path, help="serve a site built by mdbook.py instead of a preset")
    parser.add_argument("--test", type=Path, nargs="?", const=ROOT / "tests/book.cjs", metavar="SCRIPT",
                        help="run a Chromium check and exit (default: check all runnable examples)")
    parser.add_argument("--port", type=int)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--payload", type=Path)
    args = parser.parse_args()
    if args.book:
        if args.preset or args.sdk or args.payload or not (args.book / "index.html").is_file():
            parser.error("--book takes a built site instead of preset, --sdk and --payload")
        return serve(args.book, args.port if args.port is not None else (0 if args.test else 8000), args.book, args.test)
    if args.test or not args.preset:
        parser.error("supply a preset or --book SITE [--test]")
    preset = tomllib.loads(args.preset.read_text())
    sdk = args.sdk or ROOT / "build/sdk" / preset["nightly"]
    payload = args.payload or ROOT / "build/payloads" / args.preset.stem
    if not (sdk / "websandbox.js").is_file() or not (payload / "manifest.json").is_file():
        parser.error(f"build {sdk} and {payload} first")
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        site = Path(tmp)
        (site / "index.html").symlink_to(Path(__file__).with_name("browser.html").resolve())
        (site / "sdk").symlink_to(sdk.resolve())
        (site / "payload").symlink_to(payload.resolve())
        case = (args.preset.parent / preset["test"]).read_text() if "test" in preset else SMOKE
        (site / "case.rs").write_text(case)
        return serve(site, args.port if args.port is not None else 8000, args.preset)


if __name__ == "__main__":
    sys.exit(main())

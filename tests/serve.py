"""Serve the browser check, one staged SDK and one baked preset on loopback."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toolchain import ROOT, SMOKE


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preset", type=Path)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--payload", type=Path)
    args = parser.parse_args()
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
        with ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=site)) as server:
            print(f"Open http://127.0.0.1:{server.server_port}/ to test {args.preset}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()

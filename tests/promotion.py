"""Exercise the draft gate offline with a prepared release. No GitHub or Docker calls."""

import argparse
from contextlib import chdir
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github"))
import draft
from release import BROWSER_KIT, write_metadata
from toolchain import sha256


def check(dist):
    manifest = json.loads((dist / "manifest.json").read_bytes())
    release = manifest["release"]
    assets = [{"id": n, "name": path.name, "size": path.stat().st_size, "state": "uploaded",
               "digest": f"sha256:{sha256(path)}"} for n, path in enumerate(sorted(dist.iterdir()), 1)]
    record = {"id": 42, "draft": True, "prerelease": False, "tag_name": release["tag"],
              "target_commitish": release["source_commit"], "name": "Example", "body": "Notes", "assets": assets}
    test = TestCase()
    for change in ({"draft": False}, {"target_commitish": "main"}, {"assets": assets + [assets[0]]}):
        with test.assertRaises(SystemExit):
            draft.snapshot(record | change, 42, release)

    repo = "repos/example/websandbox"
    updates = []

    def api(path, *args):
        if path == f"{repo}/git/matching-refs/tags/{release['tag']}":
            return []
        test.assertEqual(path, f"{repo}/releases/42")
        if args:
            updates.append(args)
            return record | {"draft": False, "html_url": "mock publication"}
        return record

    def download(command, *, stdout, check):
        item = next(a for a in assets if a["name"] == Path(stdout.name).name)
        test.assertEqual(command[2], f"{repo}/releases/assets/{item['id']}")
        with (dist / item["name"]).open("rb") as source:
            shutil.copyfileobj(source, stdout)

    env = {"DRAFT_ID": "42", "GITHUB_REPOSITORY": "example/websandbox", "NIGHTLY": manifest["nightly"],
           "GITHUB_OUTPUT": "output"}
    with (tempfile.TemporaryDirectory(dir=Path.cwd()) as work, chdir(work),
          mock.patch.dict(os.environ, env, clear=True), mock.patch.object(draft, "api", api),
          mock.patch.object(draft, "subprocess") as commands, mock.patch.object(sys, "argv", ["draft.py", "fetch"])):
        commands.run.side_effect = download
        draft.main()
        test.assertFalse(updates)
        sys.argv[1] = "publish"
        with test.assertRaisesRegex(SystemExit, "missing verification"):
            draft.main()
        os.environ["VERIFIED"] = Path("output").read_text().strip().removeprefix("snapshot=")
        # A replacement with the same bytes still has a new asset ID.
        with mock.patch.dict(assets[0], id=99), test.assertRaisesRegex(SystemExit, "draft changed"):
            draft.main()
        test.assertFalse(updates)
        draft.main()
        test.assertEqual(len(updates), 1)
        test.assertIn("PATCH", updates[0])
        test.assertIn("draft=false", updates[0])

        downloaded = Path("build/candidate/dist")
        with (downloaded / BROWSER_KIT).open("r+b") as archive:
            byte = archive.read(1)[0]
            archive.seek(0)
            archive.write(bytes([byte ^ 1]))
        pair = draft.ReviewedPair(draft.Toolchain(manifest["nightly"]))
        with test.assertRaisesRegex(SystemExit, "reviewed archive"):
            pair.check(downloaded, finalized=True)
        # An internally consistent, re-checksummed replacement isn't the reviewed pair either.
        manifest["archives"][BROWSER_KIT]["sha256"] = sha256(downloaded / BROWSER_KIT)
        write_metadata(downloaded, manifest)
        with test.assertRaisesRegex(SystemExit, "manifest does not match"):
            pair.check(downloaded, finalized=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    check(parser.parse_args().dist.resolve())
    print("Prepared files and offline draft checks passed")

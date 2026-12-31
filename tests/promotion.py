"""Offline release gate tests with tiny real tar.zst kits and simulated GitHub responses."""

from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github"))
import draft
import release
from toolchain import sha256


class Promotion(TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd()))
        self.enterContext(chdir(work))
        self.tools = SimpleNamespace(nightly="fixture", recipe=Path.cwd(), pins={"rust": "pinned"}, recipe_hashes=dict)
        self.enterContext(mock.patch.object(draft, "Toolchain", return_value=self.tools))
        self.main = "a" * 40
        self.tag = "v1.2.3"
        self.enterContext(mock.patch.dict(os.environ, GITHUB_REPOSITORY="example/websandbox", GITHUB_SHA=self.main,
                                          GITHUB_REF="refs/heads/main", OPERATION="publish", RELEASE_TAG=self.tag,
                                          NIGHTLY="fixture", GITHUB_OUTPUT="stage-output", VERIFIED=""))
        self.refs, self.releases, self.updates = [], [], []
        self.enterContext(mock.patch.object(draft, "api", self.api))
        self.gh = self.enterContext(mock.patch.object(draft, "subprocess")).run
        self.gh.side_effect = self.gh_command

        Path("compiler").write_bytes(b"binary")
        Path("wrapper").hardlink_to("compiler")
        Path("sdk").write_bytes(b"sdk")
        Path(release.NOTICE).write_bytes(b"notices")
        Path("recipe.toml").write_text('rust = "pinned"\n')
        Path("notices.toml").write_text("[recipe]\n[common]\n[host]\n[browser]\n")
        self.native = {"compiler": {"markers": ["discarded"]}}
        self.pack()
        baseline = ['base = "payload"', '[native.compiler]', 'markers = ["discarded"]']
        for kind, name in (("host", release.HOST_KIT), ("browser", release.BROWSER_KIT)):
            groups, _, _ = release.contents(draft.DIST / name, kind)
            baseline.append(f"[{kind}]")
            baseline.extend(f'"{key}" = "{value}"' for key, value in groups.items())
        Path("review.toml").write_text("\n".join(baseline))

    def pack(self):
        # Stub the compiler and source trees, not the packer's manifest or archives.
        if draft.DIST.exists():
            draft.DIST.rename("previous")
        work = draft.DIST.parent
        notice = Path(release.NOTICE)
        hashes = {notice.name: sha256(notice)}
        for kind in ("host", "browser"):
            (work / kind).mkdir(parents=True, exist_ok=True)
            (work / kind / notice.name).write_bytes(notice.read_bytes())
        (work / "sdk").mkdir(exist_ok=True)
        (work / "sdk/notices.json").write_text(json.dumps(hashes))
        host = [(Path(item), f"bin/{item}") for item in ("compiler", "wrapper")]
        browser = [(Path("sdk"), "bin/sdk")]
        with (mock.patch.object(release, "check_recipe", return_value={}),
              mock.patch.object(release, "audit_native", return_value=self.native),
              mock.patch.object(release, "host_files", return_value=host),
              mock.patch.object(release, "browser_files", return_value=("payload", browser)),
              mock.patch.object(release.notices, "stage", return_value=hashes)):
            release.pack(self.tools, work, 1)

    def api(self, path, *args):
        repo = "repos/example/websandbox"
        if path == f"{repo}/git/ref/heads/main":
            return {"object": {"sha": self.main}}
        if path == f"{repo}/git/matching-refs/tags/{self.tag}":
            return self.refs
        if path == f"{repo}/releases?per_page=100":
            self.assertEqual(args, ("--paginate", "--slurp"))
            return [[], self.releases]
        self.assertEqual(path, f"{repo}/releases/42")
        if args:
            self.updates.append(args)
            return self.releases[0] | {"draft": False, "html_url": "mock publication"}
        return self.releases[0]

    def gh_command(self, command, *, check, stdout=None):
        if stdout:
            item = next(a for a in self.releases[0]["assets"] if a["name"] == Path(stdout.name).name)
            self.assertEqual(command[2], f"repos/example/websandbox/releases/assets/{item['id']}")
            stdout.write(self.uploads[item["name"]])
            return
        self.assertEqual(command[:4], ["gh", "release", "create", self.tag])
        self.assertIn("--draft", command)
        self.assertEqual(command[command.index("--target") + 1], os.environ["GITHUB_SHA"])
        self.uploads = {path.name: path.read_bytes() for path in command[-5:]}
        assets = [{"id": i, "name": name, "size": len(data), "state": "uploaded",
                   "digest": f"sha256:{hashlib.sha256(data).hexdigest()}"}
                  for i, (name, data) in enumerate(self.uploads.items(), 1)]
        self.releases.append({"id": 42, "draft": True, "prerelease": False, "tag_name": self.tag,
                              "target_commitish": self.main, "name": command[command.index("--title") + 1],
                              "body": command[command.index("--notes") + 1], "assets": assets})

    def invoke(self, command):
        with mock.patch.object(sys, "argv", ["draft.py", command]):
            draft.main()

    def test_targeted_review_before_upload(self):
        # All checksums, even the updated notice attachment, are internally consistent.
        Path("compiler").write_bytes(b"edited")
        Path(release.NOTICE).write_bytes(b"changed")
        self.native["compiler"]["markers"] = ["unknown"]
        self.pack()
        with self.assertRaises(SystemExit) as failure:
            self.invoke("stage")
        for delta in ("host: bin", "native: compiler", "host: licenses/host", "browser: licenses/browser"):
            self.assertIn(delta, str(failure.exception))
        self.assertNotIn("browser: bin", str(failure.exception))
        self.gh.assert_not_called()

    def test_installation_metadata(self):
        Path("wrapper").unlink()
        Path("wrapper").write_bytes(Path("compiler").read_bytes())
        Path("sdk").chmod(0o755)
        self.pack()
        with self.assertRaisesRegex(SystemExit, "(?s)host: bin.*browser: bin"):
            self.invoke("stage")

    def test_preflight(self):
        self.invoke("check")
        self.releases.append({"tag_name": self.tag, "draft": True})
        with self.assertRaisesRegex(SystemExit, "draft or release"):
            self.invoke("stage")
        self.refs.append({"ref": f"refs/tags/{self.tag}"})
        with self.assertRaisesRegex(SystemExit, "tag .* already exists"):
            self.invoke("check")
        self.main = "b" * 40
        with self.assertRaisesRegex(SystemExit, "main has moved"):
            self.invoke("check")
        self.gh.assert_not_called()

    def stage(self):
        self.invoke("stage")
        outputs = dict(line.split("=") for line in Path("stage-output").read_text().splitlines())
        os.environ.update(DRAFT_ID=outputs["draft_id"], STAGED=outputs["snapshot"], GITHUB_OUTPUT="fetch-output")
        draft.DIST.rename("original")  # The fresh job has only GitHub's files.

    def test_wrong_upload_never_reaches_verification(self):
        def wrong_upload(*args, **kwargs):
            self.gh_command(*args, **kwargs)
            self.releases[0]["assets"][0]["digest"] = "sha256:" + "0" * 64

        self.gh.side_effect = wrong_upload
        with self.assertRaisesRegex(SystemExit, "upload does not match"):
            self.invoke("stage")
        self.assertFalse(Path("stage-output").exists())

    def test_damaged_download(self):
        self.stage()
        self.uploads[release.HOST_KIT] = b"different bytes"
        with self.assertRaisesRegex(SystemExit, "downloaded bytes"):
            self.invoke("fetch")
        self.assertFalse(Path("fetch-output").exists())

    def test_reuse_and_publish_exact_snapshot(self):
        before = sha256(draft.DIST / release.HOST_KIT)
        os.utime("compiler", (100, 100))
        self.pack()
        self.assertNotEqual(sha256(draft.DIST / release.HOST_KIT), before)
        self.stage()
        final = json.loads(self.uploads["manifest.json"])
        self.assertEqual(final["release"], {"tag": self.tag, "source_commit": self.main,
                                            "review_sha256": sha256(Path("review.toml"))})
        self.assertEqual(final["redistribution_pending"], [])
        for name in (release.HOST_KIT, release.BROWSER_KIT, release.NOTICE):
            self.assertEqual(self.uploads[name], (Path("original") / name).read_bytes())
        record = self.releases[0]
        with mock.patch.dict(record, body="edited"), self.assertRaisesRegex(SystemExit, "draft changed"):
            self.invoke("fetch")
        self.invoke("fetch")
        for name, data in self.uploads.items():
            self.assertEqual((draft.DIST / name).read_bytes(), data)
        with self.assertRaisesRegex(SystemExit, "missing verification"):
            self.invoke("publish")
        os.environ["VERIFIED"] = Path("fetch-output").read_text().strip().removeprefix("snapshot=")
        with mock.patch.dict(record["assets"][0], id=99), self.assertRaisesRegex(SystemExit, "draft changed"):
            self.invoke("publish")
        self.assertFalse(self.updates)
        self.invoke("publish")
        self.assertEqual(self.updates, [("--method", "PATCH", "-F", "draft=false", "-f", f"tag_name={self.tag}",
                                         "-f", f"target_commitish={self.main}")])


if __name__ == "__main__":
    unittest.main()

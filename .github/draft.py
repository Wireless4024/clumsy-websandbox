"""Verify a GitHub draft by ID, or publish that same verified snapshot."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release import ASSETS, ReviewedPair
from toolchain import Toolchain


def api(path, *args):
    return json.loads(subprocess.check_output(["gh", "api", path, *args]))


def snapshot(draft, draft_id, release):
    if (draft["id"] != draft_id or not draft["draft"] or draft["prerelease"]
            or draft["tag_name"] != release["tag"] or draft["target_commitish"] != release["source_commit"]):
        sys.exit("expected an unpublished draft targeting the reviewed tag and source commit")

    assets = {}
    for item in draft["assets"]:
        name = item["name"]
        if (name in assets or name not in ASSETS or item["state"] != "uploaded"
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", item.get("digest") or "")):
            sys.exit("unexpected, duplicate or incomplete draft asset")
        assets[name] = {key: item[key] for key in ("id", "size", "digest")}
    if set(assets) != set(ASSETS):
        sys.exit("incomplete draft release")

    # Download counts change during verification. Bind the release text and
    # the actual asset identities instead, including replacements of equal size.
    state = {key: draft[key] for key in ("id", "tag_name", "target_commitish", "name", "body")}
    state["assets"] = assets
    return assets, hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def fetch(repo, assets, pair, dist):
    dist.mkdir(parents=True)
    for name, asset in assets.items():
        path = f"{repo}/releases/assets/{asset['id']}"
        with (dist / name).open("xb") as out:
            subprocess.run(["gh", "api", path, "-H", "Accept: application/octet-stream"], stdout=out, check=True)
    _, hashes = pair.check(dist, finalized=True)
    for name, digest in hashes.items():
        asset = assets[name]
        if asset["digest"] != f"sha256:{digest}" or asset["size"] != (dist / name).stat().st_size:
            sys.exit(f"{name}: GitHub asset does not match the downloaded bytes")
        print(f"{digest}  {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("fetch", "publish"))
    args = parser.parse_args()
    if not re.fullmatch(r"[1-9][0-9]*", os.environ.get("DRAFT_ID", "")):
        parser.error("supply a numeric draft release ID")
    draft_id = int(os.environ["DRAFT_ID"])
    repo = f"repos/{os.environ['GITHUB_REPOSITORY']}"
    path = f"{repo}/releases/{draft_id}"
    pair = ReviewedPair(Toolchain(os.environ["NIGHTLY"]))
    tag = pair.release["tag"]
    # GitHub ignores target_commitish when a tag already exists.
    refs = api(f"{repo}/git/matching-refs/tags/{tag}")
    if any(ref["ref"] == f"refs/tags/{tag}" for ref in refs):
        sys.exit(f"tag {tag} already exists")
    assets, current = snapshot(api(path), draft_id, pair.release)
    if args.operation == "fetch":
        fetch(repo, assets, pair, Path("build/candidate/dist"))
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"snapshot={current}", file=output)
        return

    if current != os.environ.get("VERIFIED"):
        sys.exit("draft changed or missing verification; refusing publication")
    result = api(path, "--method", "PATCH", "-F", "draft=false", "-f", f"tag_name={tag}",
                 "-f", f"target_commitish={pair.release['source_commit']}")
    if (result["id"] != draft_id or result["draft"] or result["tag_name"] != tag
            or result["target_commitish"] != pair.release["source_commit"]):
        sys.exit("publication not confirmed; inspect the release before taking further action")
    print(result["html_url"])


if __name__ == "__main__":
    main()

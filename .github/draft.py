"""Stage one reviewed main build, fetch that exact draft, or publish it after verification."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release import ASSETS, NOTICE, review, write_metadata
from toolchain import Toolchain, sha256

DIST = Path("build/candidate/dist")


def api(path, *args):
    return json.loads(subprocess.check_output(["gh", "api", path, *args]))


def check_target(repo, release):
    if api(f"{repo}/git/ref/heads/main")["object"]["sha"] != release["source_commit"]:
        sys.exit("main has moved since dispatch; refusing to release an older commit")
    # GitHub ignores target_commitish when a tag already exists.
    tag = release["tag"]
    refs = api(f"{repo}/git/matching-refs/tags/{tag}")
    if any(ref["ref"] == f"refs/tags/{tag}" for ref in refs):
        sys.exit(f"tag {tag} already exists")


def releases(repo, tag):
    # With push access this includes drafts. Never reuse or overwrite an old one.
    pages = api(f"{repo}/releases?per_page=100", "--paginate", "--slurp")
    return [item for page in pages for item in page if item["tag_name"] == tag]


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


def stage(repo, release):
    tools = Toolchain(os.environ["NIGHTLY"])
    manifest, baseline = review(tools, DIST)
    # The disposable builder owns dist. Finalize only the two metadata files
    # alongside it; upload the three reviewed files directly, without repacking.
    metadata = DIST.parent
    manifest["release"] = release | {"review_sha256": baseline}
    manifest["redistribution_pending"] = []
    hashes = write_metadata(metadata, manifest)
    files = {name: (metadata if name in ("manifest.json", "SHA256SUMS") else DIST) / name for name in ASSETS}
    tag = release["tag"]
    title = f"WebSandbox {tag}"
    notes = (f"Rust {tools.nightly}. Linux x86-64 GNU prebaker and browser SDK. "
             f"Keep both license directories; see {NOTICE}.\n\nSHA-256 of SHA256SUMS: `{hashes['SHA256SUMS']}`")
    subprocess.run(["gh", "release", "create", tag, "--repo", os.environ["GITHUB_REPOSITORY"], "--draft",
                    "--target", release["source_commit"], "--title", title, "--notes", notes, *files.values()], check=True)
    created = releases(repo, tag)
    if len(created) != 1:
        sys.exit("cannot identify a unique new draft")
    draft, = created
    assets, state = snapshot(draft, draft["id"], release)
    if draft["name"] != title or draft["body"].strip() != notes:
        sys.exit("draft text does not match this build")
    for name, path in files.items():
        if assets[name]["digest"] != f"sha256:{hashes[name]}" or assets[name]["size"] != path.stat().st_size:
            sys.exit(f"{name}: upload does not match the reviewed build")
        print(f"{hashes[name]}  {name}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print(f"draft_id={draft['id']}", file=output)
        print(f"snapshot={state}", file=output)


def fetch(repo, assets, dist):
    dist.mkdir(parents=True)
    for name, asset in assets.items():
        path = f"{repo}/releases/assets/{asset['id']}"
        with (dist / name).open("xb") as out:
            subprocess.run(["gh", "api", path, "-H", "Accept: application/octet-stream"], stdout=out, check=True)
        digest = sha256(dist / name)
        if asset["digest"] != f"sha256:{digest}" or asset["size"] != (dist / name).stat().st_size:
            sys.exit(f"{name}: GitHub asset does not match the downloaded bytes")
        print(f"{digest}  {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("check", "stage", "fetch", "publish"))
    args = parser.parse_args()
    if os.environ["GITHUB_REF"] != "refs/heads/main" or os.environ["OPERATION"] != "publish":
        parser.error("release requires a publish dispatch from main")
    tag = os.environ["RELEASE_TAG"]
    if not re.fullmatch(r"v(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", tag):
        parser.error("supply an unused vMAJOR.MINOR.PATCH tag")
    repo = f"repos/{os.environ['GITHUB_REPOSITORY']}"
    release = {"tag": tag, "source_commit": os.environ["GITHUB_SHA"]}
    check_target(repo, release)
    if args.operation in ("check", "stage"):
        if releases(repo, tag):
            sys.exit(f"a draft or release for {tag} already exists")
        if args.operation == "stage":
            stage(repo, release)
        return

    if not re.fullmatch(r"[1-9][0-9]*", os.environ.get("DRAFT_ID", "")):
        parser.error("supply a numeric draft release ID")
    draft_id = int(os.environ["DRAFT_ID"])
    path = f"{repo}/releases/{draft_id}"
    assets, current = snapshot(api(path), draft_id, release)
    if args.operation == "fetch":
        if current != os.environ.get("STAGED"):
            sys.exit("draft changed or missing build snapshot")
        fetch(repo, assets, DIST)
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"snapshot={current}", file=output)
        return

    if current != os.environ.get("VERIFIED"):
        sys.exit("draft changed or missing verification")
    result = api(path, "--method", "PATCH", "-F", "draft=false", "-f", f"tag_name={tag}",
                 "-f", f"target_commitish={release['source_commit']}")
    if (result["id"] != draft_id or result["draft"] or result["tag_name"] != tag
            or result["target_commitish"] != release["source_commit"]):
        sys.exit("publication not confirmed; inspect the release before taking further action")
    print(result["html_url"])


if __name__ == "__main__":
    main()

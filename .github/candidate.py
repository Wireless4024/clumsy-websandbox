"""Run the manual candidate workflow on a Linux runner, measuring outside Docker."""

import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import time


def commands(targets, output):
    for target in targets:
        image = f"websandbox-{target}"
        yield f"Prepare {target} image", ["docker", "build", "--platform", "linux/amd64",
                                         "--target", target, "-t", image, "."]
        if target == "builder":
            yield "Start clean build", ["docker", "run", "--rm", "-v", f"{output}:/out",
                                        "-e", "WEBSANDBOX_PHASE_FILE=/out/phase", image]
        else:
            yield "Extract, bake and test in Chromium", ["docker", "run", "--rm", "--shm-size=2g",
                                                        "-v", f"{output}/dist:/candidate:ro", image]


def filesystems(paths):
    groups = {}
    for path in paths:
        groups.setdefault(path.stat().st_dev, []).append(path)
    return {", ".join(map(str, group)): group[0] for group in groups.values()}


def available(mounts):
    values = {label: shutil.disk_usage(path).free for label, path in mounts.items()}
    memory = Path("/proc/meminfo").read_text().splitlines()
    values["RAM (MemAvailable)"] = next(int(s.split()[1]) * 1024 for s in memory if s.startswith("MemAvailable:"))
    return values


def measure(steps, mounts, marker, summary):
    start = time.monotonic()
    initial = available(mounts)
    minima = {key: (size, "Start") for key, size in initial.items()}
    timings = []
    try:
        for label, command in steps:
            marker.write_text(label)
            before = time.monotonic()
            print("+", *command, flush=True)
            with subprocess.Popen(command) as process:
                while process.returncode is None:
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        pass
                    phase = marker.read_text().strip() or label
                    for key, size in available(mounts).items():
                        if size < minima[key][0]:
                            minima[key] = size, phase
            timings.append((label, time.monotonic() - before, process.returncode))
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command)
    finally:
        print(f"### Runner resources ({time.monotonic() - start:.1f} s)\n", file=summary)
        for label, seconds, code in timings:
            print(f"- {label}: {seconds:.1f} s, exit {code}", file=summary)
        print("\nRunner-wide available bytes, sampled every second and at command exit.\n", file=summary)
        print("| Resource | Initial | Minimum | Largest drop | Phase at minimum |", file=summary)
        print("|---|---:|---:|---:|---|", file=summary)
        for key, (low, phase) in minima.items():
            print(f"| {key} | {initial[key]:,} | {low:,} | {initial[key] - low:,} | {phase} |", file=summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", nargs="+", choices=("builder", "verifier"))
    args = parser.parse_args()
    output = Path("build/candidate").resolve()
    output.mkdir(parents=True, exist_ok=True)
    storage = subprocess.check_output(["docker", "info", "--format", "{{.DockerRootDir}}"], text=True).strip()
    paths = [Path("/"), Path.cwd(), Path(os.environ["RUNNER_TEMP"]), Path("/tmp"), Path(storage)]
    # With the containerd image store, layers can live outside DockerRootDir.
    if Path("/var/lib/containerd").exists():
        paths.append(Path("/var/lib/containerd"))
    summary = io.StringIO()
    try:
        print(f"Runner image: {os.environ.get('ImageOS', 'unknown')} {os.environ.get('ImageVersion', '')}\n", file=summary)
        measure(commands(args.targets, output), filesystems(paths), output / "phase", summary)
        manifest = json.loads((output / "dist/manifest.json").read_text())
        print(f"\n**{manifest['nightly']}**\n", file=summary)
        for name, entry in manifest["archives"].items():
            print(f"- `{name}`: {entry['stored']:,} bytes ({entry['size']:,} unpacked)", file=summary)
    finally:
        # gh run view --log doesn't include the web UI's step summary.
        report = summary.getvalue()
        print(report, end="")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as step:
            step.write(report)


if __name__ == "__main__":
    main()

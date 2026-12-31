#!/usr/bin/env python3
"""Native bootstrap links only. Never install this driver in a Rust sysroot."""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


def startup_inputs(inputs, discarded):
    # Inspect the actual startup objects now: a later pack can run after a
    # libc upgrade. In particular, crt1.o and Scrt1.o aren't interchangeable.
    records = {}
    for item in inputs:
        path = Path(item.rsplit("(", 1)[0] if item.endswith(")") else item)
        if not path.name.endswith(("crt1.o", "crti.o", "crtn.o")) and path.name != "libc_nonshared.a":
            continue
        with path.open("rb") as f:
            record = {"sha256": hashlib.file_digest(f, "sha256").hexdigest()}
        records[Path(item).name] = record
        if path.name.endswith("crt1.o"):
            info = subprocess.check_output(["readelf", "-WSs", path], text=True, env=dict(os.environ, LC_ALL="C"))
            sections = dict(re.findall(r"^\s*\[\s*(\d+)\]\s+(\S+)", info, re.M))
            symbols = {}
            for line in info.splitlines():
                fields = line.split()
                if len(fields) == 8 and fields[6].isdigit() and fields[3] != "SECTION":
                    section = sections[fields[6]]
                    symbols[fields[7]] = {"section": section, "discarded": f"{item}:({section})" in discarded}
            if "_start" not in symbols:
                sys.exit(f"{item}: cannot inspect startup definitions")
            record["symbols"] = symbols
    return records


prefix = Path(__file__).resolve().parents[1]
lld = prefix / "bin/ld.lld"
args = sys.argv[1:]
# Clang moves the entire command into a quoted response file once the
# native link (notably rustc plus its rlibs) exceeds its argv threshold.
if len(args) == 1 and args[0].startswith("@"):
    args = shlex.split(Path(args[0][1:]).read_text())
if "-o" not in args:  # linker version probes
    os.execv(lld, [lld, *args])

# Rust's bootstrap std explicitly asks for -lgcc_s under -nodefaultlibs.
# Supply the unwinder and arithmetic builtins even on those links. With the
# native C++ driver, libc++.a contains the matching libc++abi objects.
output = args[args.index("-o") + 1]
args = [arg for arg in args if arg != "-lgcc_s"]
command = [lld, *args, prefix / "lib/libunwind.a",
           prefix / "lib/clang/22/lib/linux/libclang_rt.builtins-x86_64.a",
           "--build-id=sha1", "--trace", "--print-gc-sections=-"]
# LLD's map can omit merged constants even when they survive. Keep explicit
# discard evidence for startup sections, not the entire Rust GC report.
inputs, discarded = [], set()
with subprocess.Popen(command, stdout=subprocess.PIPE) as linker:
    for line in linker.stdout:
        if line.startswith(b"removing unused section "):
            if b"crt1.o:(" in line:
                discarded.add(line.removeprefix(b"removing unused section ").decode().rstrip())
        else:
            inputs.append(line.decode().rstrip())
    if linker.wait():
        sys.exit(linker.returncode)

# CMake can strip debug sections and change RPATHs at install time. The
# build ID survives both and follows the ELF through Rust's staging renames.
notes = subprocess.check_output(["readelf", "-n", output], env=dict(os.environ, LC_ALL="C"))
build_id = re.search(rb"Build ID: ([0-9a-f]+)", notes)[1].decode()
trace = {"inputs": inputs, "startup": startup_inputs(inputs, discarded)}
(prefix / "links" / f"{build_id}.json").write_text(json.dumps(trace))

#!/usr/bin/env python3
"""Native bootstrap links only. Never install this driver in a Rust sysroot."""

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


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
result = subprocess.run([lld, *args, prefix / "lib/libunwind.a",
                         prefix / "lib/clang/22/lib/linux/libclang_rt.builtins-x86_64.a",
                         "--build-id=sha1", "--trace"], stdout=subprocess.PIPE)
if result.returncode:
    sys.exit(result.returncode)

# CMake can strip debug sections and change RPATHs at install time. The
# build ID survives both and follows the ELF through Rust's staging renames.
notes = subprocess.check_output(["readelf", "-n", output], env=dict(os.environ, LC_ALL="C"))
build_id = re.search(rb"Build ID: ([0-9a-f]+)", notes)[1].decode()
(prefix / "links" / build_id).write_bytes(result.stdout)

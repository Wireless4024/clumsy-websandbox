#!/usr/bin/env -S python3 -I
"""Cargo's rustc wrapper for the browser target. Adapted from the procedure
in rust-playground-inbrowser's wasm-proc-macros.py (see THIRD_PARTY.md).
"""

import json
import os
from pathlib import Path
import sys

rustc, *args = sys.argv[1:]
index = Path(os.environ.pop("WEBSANDBOX_MACROS"))

if "--target" in args:
    # Point target metadata at a WASI module, never the host's shared object.
    for i, flag in enumerate(args):
        if flag == "--extern" and args[i + 1].endswith(".so"):
            name, path = args[i + 1].split("=", 1)
            record = index.parent / Path(path).name
            if not record.is_file():
                sys.exit(f"no WASI build for {name} ({path})")
            args[i + 1] = f"{name}={record.read_text()}"
elif "--crate-type" in args and args[args.index("--crate-type") + 1] == "proc-macro":
    # Cargo aliases don't necessarily match library names. Tie the full
    # manifest path to the exact host artifact, including its unit hash.
    wasm = json.loads(index.read_text()).get(os.environ["CARGO_MANIFEST_DIR"])
    if wasm:
        crate = args[args.index("--crate-name") + 1]
        extra = next(a.removeprefix("extra-filename=") for a in args if a.startswith("extra-filename="))
        (index.parent / f"lib{crate}{extra}.so").write_text(wasm)

os.execv(rustc, [rustc, *args])

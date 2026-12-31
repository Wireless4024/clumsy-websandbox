# clumsy-websandbox

Copyright (c) The clumsy-websandbox contributors

Original work, including the browser SDK, is licensed under either the
[MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE),
at your option. This choice does not apply to third-party material.

## Source distribution

The build tooling and recipe include adaptations of rust-playground-inbrowser
by bjorn3 and Ryan Buckley under Apache-2.0 only. The patches use portions of
Rust (Copyright (c) The Rust Project Contributors) and Wild under Apache-2.0.
See `THIRD_PARTY.md` in the source tree for the upstream revisions and changes.

## Staged browser SDK

Keep this notice, the SDK license files and the browser license directory
together. See its `index.html` for the compiler and linker notices, including
the MPL-2.0 source for `colored`. For additional baked crates, keep the
payload's `CRATE-NOTICES.txt` and supply any required sources as well.

- `kernel/` contains browser-kernel under Apache-2.0 (see `kernel/LICENSE`).
- `libwebsandbox.rlib` includes standard library code from the Rust Project
  Contributors under Apache-2.0.
- `zstd.wasm` includes Zstandard and xxHash under BSD-3-Clause (see
  `ZSTD-LICENSE.txt`), wasi-libc code under Apache-2.0, Doug Lea's dlmalloc
  under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) and
  cloudlibc's `errno.c` under the following BSD-2-Clause terms.

```text
Copyright (c) 2015-2016 Nuxi, https://nuxi.nl/
Copyright (c) 2015-2017 Nuxi (https://nuxi.nl/) and contributors.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:
1. Redistributions of source code must retain the above copyright
   notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright
   notice, this list of conditions and the following disclaimer in the
   documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE AUTHOR AND CONTRIBUTORS ``AS IS'' AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED.  IN NO EVENT SHALL THE AUTHOR OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
SUCH DAMAGE.
```

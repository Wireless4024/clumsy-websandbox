# Third-party sources

These notes cover the source recipe for `nightly-2026-12-16`, the prebaker and
the browser SDK. The [license choice for original work](NOTICE.md) does not
relicense third-party material. For upstream portions of the Rust and Wild
patches we use the [Apache-2.0](LICENSE-APACHE) option.

## Recipe and build tools

- [Rust](https://github.com/rust-lang/rust/tree/2c3183f9cef74f42992e26affac98c07c2e24ac2),
  Copyright (c) The Rust Project Contributors (Apache-2.0 OR MIT), is the base
  for [rust.patch](recipes/nightly-2026-12-16/rust.patch). Its diff headers
  identify the affected compiler, in-tree Cranelift backend, `library/proc_macro`,
  bootstrap, workspace manifest and lockfile sources.
- [rust-playground-inbrowser](https://github.com/ryancbuckley/rust-playground-inbrowser/tree/f5298630dda0f2dc2b44f6ae1b54add7a77d8316)
  (Apache-2.0): `rust.patch` combines and adapts work by **bjorn3** and
  **Ryan Buckley** from `patches/rust/` (series 01–15, 17, 20, 22, 23).
  The port uses Rust's in-tree Cranelift 0.138 with `clif-to-wasm` 0.4.0,
  forwards the compiler environment to proc macros and updates the dependency
  graph. It omits upstream tool, test and documentation changes outside the
  compiler build. [bootstrap.toml](recipes/nightly-2026-12-16/bootstrap.toml)
  adapts the configuration from that series for a relocatable SDK, locked
  dependencies and nightly-style debug settings. [toolchain.py](toolchain.py)
  adapts the build sequence and flags from `scripts/build-rustc.sh` for the
  browser target. [crates.py](crates.py) and [wasm_macros.py](wasm_macros.py)
  adapt `crates/build.py` and `crates/wasm-proc-macros.py` for selected
  workspace libraries, Cargo unit-graph features, local macro packages and
  manifest-based matching of host and WASI artifacts. The upstream playground
  and its frontend are not included.
- [Wild](https://github.com/wild-linker/wild/tree/1f1538211df2d9b0a45bfc63ef3160672b00091e)
  (Apache-2.0 OR MIT): [wild.patch](recipes/nightly-2026-12-16/wild.patch)
  changes `libwild/src/{args/wasm,platform,resolution,symbol_db}.rs` so a
  required Wasm export can pull its definition out of an archive.
- [TypeScript 5.9.3](https://github.com/microsoft/TypeScript/tree/v5.9.3)
  (Apache-2.0) compiles the first-party SDK and mdBook adapter and emits
  their public declarations. The compiler is a build tool, not part of the
  browser runtime or the distributed archives.

## Browser runtime

The toolchain fetches [browser-kernel](https://github.com/ryancbuckley/browser-kernel/tree/a2cdcb3f69bb735ec8bb0269cd1299d85460c29e)
(Apache-2.0) for the Node smoke tests. [sdk.py](sdk.py) copies its `kernel.js`,
`fs.js`, `browser-host.js`, `thread-worker.js` and `LICENSE` unchanged into
the SDK's `kernel/` directory. The SDK uses this WASI host for the compiler
and linker, not the upstream playground frontend.

The SDK's [entry macro and capture code](sdk/main.rs) are built as
`libwebsandbox.rlib` using the same Rust revision as the payload. The SDK
uses the Apache-2.0 option for Rust standard library code included in that archive.

The SDK builds `zstd.wasm` from [Zstandard 1.5.7](https://github.com/facebook/zstd/tree/v1.5.7)
as bundled in Wild's locked [zstd-sys 2.1.2+zstd.1.5.7](https://crates.io/crates/zstd-sys/2.1.2+zstd.1.5.7).
`build_decoder` in [sdk.py](sdk.py) lists the unmodified `zstd/lib/common`
and `zstd/lib/decompress` sources and exports the single-frame decompressor
and allocator functions. The build uses the BSD license option and includes
Zstandard's license and the xxHash credit in `ZSTD-LICENSE.txt`.

The decoder also links reactor startup, `abort`, `sbrk`, `dlmalloc` and
`errno` from [wasi-libc](https://github.com/WebAssembly/wasi-libc/tree/2e6fb9d8ee0cdf9e431fbcabe8af3115de000a13)
in [WASI SDK 34](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-34).
We use Apache-2.0 for wasi-libc's own code. [NOTICE.md](NOTICE.md) includes
the dlmalloc credit and the BSD-2-Clause terms for
[cloudlibc's errno.c](https://github.com/WebAssembly/wasi-libc/blob/2e6fb9d8ee0cdf9e431fbcabe8af3115de000a13/libc-bottom-half/cloudlibc/src/libc/errno/errno.c).
`sdk.py` ships that notice and both project licenses alongside the kernel
and Zstandard licenses.

## Binary distribution

Keep `websandbox/licenses/host/` with the toolchain and
`websandbox/licenses/browser/` with the browser kit. Each `index.html` links
the complete set of files for that kit. The site's `websandbox/licenses/`
links to the browser set and any baked crate notices. The release attachment
is a guide to those files, not a substitute for them. Links to build scripts and recipes in this
document refer to the WebSandbox source tree.

### Both kits

- The patched Rust compiler and libraries ship with the build's
  `rust/COPYRIGHT.html`, `rust/COPYRIGHT-library.html` and `rust/licenses/`.
  These upstream inventories also list build tools, optional dependencies and
  other targets. They are not a list of everything linked into each binary.
  `rust/library/` includes the in-tree library notices, in particular
  `compiler-builtins` and `libm`. `rust/file-notices.txt` preserves the
  file-level CORE-MATH, Sun Microsystems and David Schultz notices in libm
  and the Google MIT notices in [pulldown-cmark 0.11.3](https://crates.io/crates/pulldown-cmark/0.11.3).
  We use the Apache-2.0 alternative where offered, including for `self_cell`
  and `wasmi`. Keep the LLVM exception for Cranelift and
  [clif-to-wasm 0.4.0](https://crates.io/crates/clif-to-wasm/0.4.0).
- `browser-kernel/LICENSE.txt` covers the host's Node runner and the browser's
  WASI host, respectively.
- [WASI SDK 34](https://github.com/WebAssembly/wasi-sdk/tree/5a0bf653a1a06e1c18867567c5937006d3394a69/src)
  supplies the host's `wasm32-wasip1` startup objects, libc and libunwind,
  and runtime code for the threaded compiler and Wild, the decoder and WASI
  proc macros. `wasi/wasi-libc.txt` contains the upstream overview, dlmalloc
  credit, cloudlibc, musl and musl-fts notices, including the file-level
  terms for math, crypt, TRE and sorting code. The Preview 1 builds use
  dlmalloc, not emmalloc. `wasi/compiler-rt/` and `wasi/libunwind/` retain
  the [SDK's LLVM](https://github.com/llvm/llvm-project/tree/895aa2c896ada719451be2e3673c83da8ddf1141)
  licenses, exceptions, legacy terms and compiler-rt credits. These files
  match the corresponding files in Rust's LLVM submodule.

### Host toolchain

We build the native compiler's LLVM, LLD, libc++, libc++abi, compiler-rt
(including CRT objects) and libunwind from Rust's pinned
[rust-lang/llvm-project](https://github.com/rust-lang/llvm-project/tree/bd7951a39a64ff0079af1bdbe48711edb39b059f).
The texts in `libcxx/`, `libcxxabi/`, `wasi/compiler-rt/`, `wasi/libunwind/`,
`llvm/` and `lld/` include the corresponding licenses with LLVM exceptions and
legacy terms. `llvm/` also includes BLAKE3, the OpenBSD-derived regex code
by Henry Spencer and contributors, Todd C. Miller's string routine, xxHash,
Unicode and Alexander Peslyak's MD5 notices. `llvm/runtimes.txt` covers
additional runtime notices including Ryū (Boost Software License 1.0),
Unicode, Kokkos and DWARF. `clang/LICENSE.TXT` also covers the intrinsic
headers from [Clang 22.1.8](https://github.com/llvm/llvm-project/tree/llvmorg-22.1.8/clang/lib/Headers).

The prebuilt Clang drivers and build linker are build tools only.
The `gcc-ld` commands are Rust's wrappers for the locally built `rust-lld`.
The shipped native binaries neither bundle nor link GCC's C++ runtime,
unwinder or CRT objects. GCC and GPL texts in Rust's upstream inventory do
not identify link inputs.

**The Linux tools dynamically link to the system GNU C Library (glibc),
copyright Free Software Foundation, Inc. and contributors.** The library
and its use are covered by the GNU Lesser General Public License, version
2.1 or later. The host kit includes the [license text](https://github.com/bminor/glibc/blob/ef321e23c20eebc6d6fb4044425c00e6df27b05f/COPYING.LIB)
in `glibc/LGPL-2.1.txt`, not the glibc shared libraries. The `libc.a` in the
WASI sysroot is wasi-libc.

Check the startup inputs in the pack log against the builder's `libc6-dev`.
In [Debian glibc 2.41-12+deb13u6](https://sources.debian.org/src/glibc/2.41-12%2Bdeb13u6/),
the x86-64 startup assembly, ABI and ISA notes and all four members of
`libc_nonshared.a` have specific compiled-link permissions. Those permissions
do not cover every part of the [composite startup objects](https://github.com/bminor/glibc/blob/glibc-2.41/csu/Makefile#L181-L194).
Check whether the final executables retain the `_IO_stdin_used` ABI marker
from [init.c](https://github.com/bminor/glibc/blob/glibc-2.41/csu/init.c)
or the `_dl_relocate_static_pie` stub from [static-reloc.c](https://github.com/bminor/glibc/blob/glibc-2.41/csu/static-reloc.c).
Those two files carry LGPL terms without the additional permission.
The link audit covers what the kit ships, not libraries the OS may load for
its own services such as diagnostic backtraces.

### Browser kit

Wild (Copyright 2024-2026 Wild Linker Contributors) is distributed with its
`REUSE.toml` and licenses. `wild/packages.txt` lists the five workspace and
97 registry target units and their features, not every crate in Cargo.lock.
`wild/dependencies.txt` gives the registry URLs, checksums and license
texts, including nested Unicode and spin notices. The musl notice also
applies to `tracing-subscriber`'s `src/fmt/time/datetime.rs`.

- `colored` 3.1.1 is covered by MPL-2.0. Its **unmodified source** is
  included in `wild/colored-3.1.1.crate` (extract with `tar -xzf`). The
  WebSandbox license choice does not restrict your rights in that source.
- `wild/symbolic.txt` supplies the [repository MIT license](https://github.com/getsentry/symbolic/blob/a823d6f3f5197f5b1fe6c74c0ec126ec030a0a3a/LICENSE)
  absent from the `symbolic-common` and `symbolic-demangle` 13.9.0 archives.
  Only C++ and Rust demangling are enabled there.
- `zstd/LICENSE.txt` covers Zstandard 1.5.7 and xxHash in the SDK and Wild.

The recipe's `notices/` holds the glibc license and license-only extracts
for Rust and its dependencies, wasi-libc, LLVM Support and runtimes, and
Symbolic. The extracts identify their upstream revisions and paths.
Headers are grouped by source with whitespace normalized.

**Local builds are not cleared for redistribution.** The [release workflow](README.md#prepare-a-reviewed-release)
can reuse the recipe's binary review only when both kits match the reviewed
contents, including native link evidence, dependencies, notices and source
attachments. A matching source revision alone is not enough. Review changes
to those inputs or results before updating the affected review records.

### Additional baked crates

The WebSandbox inventory does not cover downstream workspaces. Review the
separate `CRATE-NOTICES.txt` generated for each such payload, including the
procedural macros. Preserve it with the payload and fulfill any additional
attribution and source requirements for the code you distribute.

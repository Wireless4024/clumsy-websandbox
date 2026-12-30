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

The local archives from [release.py](release.py) carry this inventory, the
project notice and licenses under `websandbox/licenses/host/` or
`websandbox/licenses/browser/`. Both include the Rust build's generated
`COPYRIGHT.html`, `COPYRIGHT-library.html` and license texts. The compiler
inventory includes [clif-to-wasm 0.4.0](https://crates.io/crates/clif-to-wasm/0.4.0)
(Apache-2.0 WITH LLVM-exception). The host uses the Rust toolchain's LLVM
and `rust-lld` to link WASI procedural macros. It includes browser-kernel's
Node runner with its license. The browser archive includes Wild's license
files and the staged SDK notices described above.

**Local candidates are not cleared for redistribution.** The SDK notices
alone do not cover the compiler, linker or crate payload. Before publishing,
review the actual binaries, including the CI LLVM distribution, Wild's
dependencies and runtime objects linked from WASI SDK 34, and supply any
additional notices. A downstream bake contains compiled code and metadata
from the selected workspace and its dependencies, including procedural
macros. Review those separately for every distributed payload or site.

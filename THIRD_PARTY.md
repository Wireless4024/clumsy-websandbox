# Third-party sources

These notes cover the source recipe for `nightly-2026-12-16` and the prebaker.
The included third-party material is used under the
[Apache License, Version 2.0](licenses/Apache-2.0.txt). This is not a license
grant for the rest of the repository or a binary distribution inventory.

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

The build fetches [browser-kernel](https://github.com/ryancbuckley/browser-kernel/tree/a2cdcb3f69bb735ec8bb0269cd1299d85460c29e)
(Apache-2.0) to run the smoke test without a web frontend, and
[WASI SDK 34](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-34).
Before distributing compiled files, account separately for Rust and its
libraries, [clif-to-wasm](https://crates.io/crates/clif-to-wasm/0.4.0)
(Apache-2.0 WITH LLVM-exception), Wild, linked WASI runtime objects and
the other included dependencies. A baked payload also contains compiled
code and metadata from the selected workspace and its dependencies, including
procedural macros. Check their licenses and notices for each distribution.

# clumsy-websandbox

Build a Rust compiler and linker that run **as WebAssembly** and produce
`wasm32-unknown-unknown` modules. Bake them, the standard library and optional
Rust crates into a payload a host can load without Cargo. No book, Clumsy
checkout or web server is needed to try it.

## Build one nightly

The [first recipe](recipes/nightly-2026-12-16/recipe.toml) targets Linux
x86-64 (GNU). Use Python 3.12+, Git, curl, a native C/C++ build environment,
Node.js 22 and rustup with `nightly-2026-12-16` already installed. Use a
printable checkout path without whitespace, double quotes, backslashes, `:` or `=`.

The build downloads Rust sources, submodules, bootstrap artifacts, crates,
the WASI SDK, Wild and a small WASI host for the smoke test.
Allow tens of GB of free space. Rust CI artifacts must still be available.

```sh
python3 -I toolchain.py nightly-2026-12-16 -j 8
```

Everything goes under `build/nightly-2026-12-16/`. The command refuses to
overwrite an existing build, including one that failed. Inspect it or move it
aside before trying another build. Never mix the compiler from one build with
Rust libraries or procedural macros from another.

| Output relative to the build directory | Purpose |
| --- | --- |
| `rust/build/wasm32-wasip1-threads/stage2/bin/rustc.wasm` | Rust compiler with the Cranelift backend linked in |
| `build-wild/wasm32-wasip1-threads/release/wild.wasm` | Linker, provided to the compiler as `wasm-ld` |
| `rust/build/x86_64-unknown-linux-gnu/stage1/` | Native compiler and matching standard libraries for the host, WASI, threaded WASI and browser Wasm |

The last step runs the Wasm compiler and linker in Node, instantiates the
resulting module and checks that `answer(41)` returns `42`. It tests neither
a browser nor third-party crate support. The runner is for **trusted** build
inputs, not an isolation boundary for running other people's projects.

## Bake a payload

After building the toolchain, use [bake.py](bake.py) with the `zstd` CLI
available. Start with just `std`, or reuse the Wild workspace downloaded by
the toolchain for a small example with a procedural macro:

```sh
python3 -I bake.py presets/plain.toml
python3 -I bake.py presets/linker-utils.toml --workspace build/nightly-2026-12-16/wild
```

For [Clumsy Tensor and NN](presets/clumsy.toml), point the same command at
the workspace root. The preset is tested with
[Clumsy `cb9c16697`](https://github.com/Wireless4024/clumsy-tensor/tree/cb9c16697d54adbfa15b95b78759a54dab916d5d):

```sh
python3 -I bake.py presets/clumsy.toml --workspace /path/to/clumsy-tensor
```

Each bake unpacks the compressed files, runs the Wasm compiler and linker
in Node and checks the resulting module before placing the payload in
`build/payloads/<preset>/`. Use `-o` for a different **new** directory.
`-j` limits Cargo jobs and parallel compression workers (default 8).

### Write a preset

Copy [linker-utils.toml](presets/linker-utils.toml) and set:

- `nightly`: the name of an already built toolchain recipe.
- `packages`: Cargo library packages in one workspace. Omit this and
  `--workspace` for `std` only. For a collection of crates, a small library
  with those direct dependencies is enough. Snippets can name the selected
  libraries and their direct dependencies, including Cargo aliases. Two
  different packages cannot claim the same visible name.
- `features` and `default-features`: optional Cargo feature list and boolean
  (defaults on). Qualify features as `package/feature` for multiple packages.
- `test`: optional path relative to the preset, containing a Rust 2024
  `cdylib` snippet. Export `answer` such that `answer(41)` returns `42`
  without host imports. Exercise the dependencies as in the
  [macro example](presets/linker-utils.rs) or [Clumsy example](presets/clumsy.rs).
  Without this field the test exercises only `std`.

The [crate builder](crates.py) reads Cargo's locked unit graph, then uses
the matching native compiler to build the target libraries. It builds
procedural macros from crates.io or local paths for `wasm32-wasip1` in a
temporary package, using the input lockfile as a seed and Cargo's local cache.
It carries over local `[patch.crates-io]` paths from the workspace root's
`Cargo.toml` when the macros use them. If the WASI build needs a dependency
not resolved for those macros in the locked workspace graph, the bake stops
rather than silently substituting a crate.

The input workspace needs `Cargo.toml` and `Cargo.lock`; its build scripts
execute on the host. Use trusted inputs. Libraries must support browser Wasm,
and macros must work with the compiler's limited WASI host. A passing test
doesn't establish compatibility with every API in a crate.

### What a host loads

`manifest.json` describes the programs (`rustc`, `wasm-ld`), files keyed by
guest path, compiler `args` and `env`, source and output paths, target and
recipe identity. Each program or file names a `blobs/<sha256>.zst` frame by
the hash of its compressed bytes. `size` is the unpacked byte count; `stored`
counts compressed bytes, counting each blob once in the manifest total.

Mount the files at their guest paths, create `/work`, write the snippet to
`source`, register `wasm-ld` and run `rustc` with the supplied `args` and `env`.
Read the linked module at `output`. The payload doesn't include the WASI host,
a browser UI, a snippet wrapper or an mdBook integration.

## Port the recipe

1. Copy `recipes/nightly-2026-12-16/` to a new dated directory. Set `rust` to
   the full `commit-hash` from `rustup run <nightly> rustc -vV`. The directory
   name selects the matching Cargo via rustup. Keep the other pins unless their
   inputs change. For a new SDK, update its URL and SHA-256 together.
2. Run `python3 -I toolchain.py <nightly> --check-patches`. This fetches only
   the two source trees, applies the patches in a temporary directory and exits.
   It is a patch check, not a compiler build.
3. Resolve upstream changes in the new recipe. Check Cranelift against
   `clif-to-wasm`, the proc-macro bridge and the Wild export handling. Keep
   the Rust lockfile changes in the patch in sync with its manifests.
   `bootstrap.toml` uses `@SDK@` for the local SDK path.
4. Run the full build, then retarget a preset and exercise the new nightly's
   Cargo graph, library artifacts and macro loading with a bake. Review
   [third-party sources and notices](THIRD_PARTY.md) before distributing binaries.

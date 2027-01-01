# Bake a payload

The preset filename selects the default output directory: `presets/clumsy.toml`
produces `build/payloads/clumsy/`. Use the same preset when [building a book](mdbook.md).
With the [packaged kits](README.md#use-the-archives), `plain` is ready to use;
bake only your additional presets. For a Clumsy bake, bring both `clumsy.toml`
and its `clumsy.rs` test from the checkout's [presets](../presets) directory.

## Bake from source

After [building the toolchain](build.md#build-one-nightly), use [bake.py](../bake.py) with the `zstd` CLI
available. Start with just `std`, or reuse the Wild workspace downloaded by
the toolchain for a small example with a procedural macro:

```sh
python3 -I bake.py presets/plain.toml
python3 -I bake.py presets/linker-utils.toml --workspace build/nightly-2026-12-16/wild
```

## Use Clumsy Tensor

For [Clumsy Tensor and NN](../presets/clumsy.toml), point the baker at
the workspace root. The preset is tested with
[Clumsy `cb9c16697`](https://github.com/Wireless4024/clumsy-tensor/tree/cb9c16697d54adbfa15b95b78759a54dab916d5d):

```sh
python3 -I bake.py presets/clumsy.toml --workspace /path/to/clumsy-tensor
```

Use this payload for [async book fragments](plugins.md#wrap-a-clumsy-fragment)
or the [Perfetto example](perfetto.md). A `plain` payload can't resolve those imports.

## Verify the payload

Each bake unpacks the compressed files, runs the Wasm compiler and linker
in Node and checks the resulting module before placing the payload in
`build/payloads/<preset>/`. Use `-o` for a different **new** directory.
`-j` limits Cargo jobs and parallel compression workers (default 8).

## Write a preset

Copy [linker-utils.toml](../presets/linker-utils.toml) and set:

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
  [macro example](../presets/linker-utils.rs) or [Clumsy example](../presets/clumsy.rs).
  Without this field the test exercises only `std`.
- `notices`: optional path relative to the preset to a UTF-8 text file with
  extra credits, license terms or source instructions for the baked crates.
  Supply it with `packages`, for example `notices = "crate-credits.txt"`.

The [crate builder](../crates.py) reads Cargo's locked unit graph, then uses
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

## Review baked crate notices

Every bake with `packages` writes `CRATE-NOTICES.txt` next to `manifest.json`.
The [collector](../crate_notices.py) follows the browser libraries and WASI
proc macros Cargo actually builds, including their target dependencies.
It skips host-only build dependencies and unused lockfile entries. It reads
registry notices from cached `.crate` archives checked against `Cargo.lock`.
For local and Git packages it reads Cargo's inherited license metadata,
`license-file`, standard package and workspace notices such as `LICENSE-MIT`,
`NOTICE`, `REUSE.toml` and `THIRD_PARTY.md`, and `LICENSES/` contents.
Review these files as **public text** before distributing the payload.

Check the output, including any missing declarations or texts flagged by the
baker. It does not determine redistribution rights, inspect generated code
or individual source headers, or provide corresponding source for you. Use
`notices` for missing or nonstandard material and rebake. Supply any required
sources separately. The compiler and SDK have their own [binary notices](../THIRD_PARTY.md#binary-distribution).

## What a host loads

`manifest.json` describes the programs (`rustc`, `wasm-ld`), files keyed by
guest path, compiler `args` and `env`, source and output paths, target and
recipe identity. Each program or file names a `blobs/<sha256>.zst` frame by
the hash of its compressed bytes. `size` is the unpacked byte count; `stored`
counts compressed bytes, counting each blob once in the manifest total.
For additional crates, `crate_notices_sha256` binds the notice file to
the payload ID. The text is not a guest file or part of the blob totals.

Mount the files at their guest paths, create `/work`, write the snippet to
`source`, register `wasm-ld` and run `rustc` with the supplied `args` and `env`.
Read the linked module at `output`. The payload doesn't include the WASI host,
a browser UI, a snippet wrapper or an mdBook integration.

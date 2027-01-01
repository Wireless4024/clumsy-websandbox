# clumsy-websandbox

Build a Rust compiler and linker that run **as WebAssembly** and produce
`wasm32-unknown-unknown` modules. Bake them, the standard library and optional
Rust crates into a payload a host can load without Cargo. The
[browser SDK](#use-the-browser-sdk) compiles and runs Rust in a tab, without
a book, a Clumsy checkout or a server that executes code. The optional
[mdBook adapter](#run-examples-in-mdbook) adds an editor and Run button.

With a [release or local archives](#use-the-archives), skip the compiler
build. Maintainers can [prepare a reviewed release](#prepare-a-reviewed-release)
from `main` with a single GitHub Actions dispatch.

## Build one nightly

The [first recipe](recipes/nightly-2026-12-16/recipe.toml) targets Linux
x86-64 (GNU). Use Python 3.12+, Git, curl, GNU tar with xz, CMake 3.20+,
Make, binutils (including `readelf`), a native C/C++ build environment,
libxml2 (`libxml2.so.2`), zlib development files, Node.js 22 and rustup
with `nightly-2026-12-16` already installed. Use a
printable checkout path without whitespace, double quotes, backslashes, `:` or `=`.

The build downloads Rust sources, submodules, bootstrap artifacts, crates,
Clang 22 build tools, the WASI SDK, Wild and a small WASI host for the smoke
test. It builds native LLVM (X86 and WebAssembly), LLD and the LLVM runtimes
from Rust's pinned LLVM sources. Allow tens of GB of free space and potentially
several hours. The Rust bootstrap artifacts must still be available.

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
| `clang/links/` | Native LLD inputs and startup section evidence keyed by ELF build ID, used for packing only |
| `recipe-sha256.json` | Hashes of the build inputs, recorded only after the smoke test passes |

The last step runs the Wasm compiler and linker in Node, instantiates the
resulting module and checks that `answer(41)` returns `42`. It tests neither
a browser nor third-party crate support. The runner is for **trusted** build
inputs, not an isolation boundary for running other people's projects.

## Build and pack a local candidate

Start with the [native prerequisites](#build-one-nightly) and `zstd` on
`PATH`. Run `npm ci --ignore-scripts` in the checkout to install the locked
TypeScript compiler for SDK staging. For a fresh build, run:

```sh
python3 -I release.py build nightly-2026-12-16 -j 4
```

This runs `toolchain.py` (including the Node smoke test) and then packs
the result. Both `build/nightly-2026-12-16/` and `dist/` must be new. If
you already have a successful build, leave its sources, installed Rust
notices and outputs in place and skip the compiler build with:

```sh
python3 -I release.py pack nightly-2026-12-16 -j 8
```

[release.py](release.py) requires the build's `recipe-sha256.json` to match
`toolchain.py`, `recipe.toml`, `bootstrap.toml`, `link.py` and both patches.
If the record is missing or the recipe changed, build a fresh toolchain.
The packer also checks the upstream revisions, applied patches and retained
Rust bootstrap configuration.
Keep browser-kernel and Wild's manifests, lockfile and license files
unmodified. Retain the toolchain's Cargo cache, Rust submodules and `clang/links/`.
The packer checks the native ELF dependencies and matches each build ID to
the build linker's trace of objects and archive members. It requires LLVM
startup objects, rejects GNU runtime inputs and checks for GCC runtime symbols
in the binaries and native archives. These checks cover the kit, not the
build tools or code in workspaces you bake later.

For the [glibc review](THIRD_PARTY.md#host-toolchain), keep the build log.
The reference builder prints its `libc6-dev` version. For each native ELF,
the packer reports the selected startup objects and nonshared archive members,
with SHA-256 of each input file (the whole archive for a member). It checks
the two startup definitions that need separate review against LLD's discarded
sections and the final ELF symbols. A stripped symbol table alone cannot
establish removal. Match the archive hashes in the log to `SHA256SUMS`.

It stages a fresh SDK, bakes and smoke-tests `std`, then writes two archives
to `dist/`. Both archives use Zstandard level 9. The individual browser
payload blobs inside use level 19. Packing does not rebuild Rust or Wild.
Use `-o` to choose a different **new** directory.

`manifest.json` records the recipe, base payload ID, archive
digests and sizes in bytes (`size` counts hard-linked files once; `stored`
is the compressed size), each kit's notice digests, native link evidence and
pending review. `SHA256SUMS` covers both archives, the manifest and the standalone
`THIRD-PARTY-NOTICES.txt`. This is local packaging, not publication or
[clearance to redistribute the binaries](THIRD_PARTY.md#binary-distribution).

[notices.py](notices.py) checks the recipe and collected third-party files
against the [nightly inventory](recipes/nightly-2026-12-16/notices.toml).
This pins Rust's generated inventories and supplemental file notices, Wild's
target packages, features and license texts, and runtime notices including
the host's glibc license. A missing or changed input stops staging; a matching
inventory is not a legal review.

### Reference build and clean verification

On Linux x86-64 with Docker, the [Dockerfile](Dockerfile) pins the Node
image, Debian package snapshot, rustup and nightly. It uses the same
`release.py build` command. Start from this checkout with a new output
directory. The compiler build lives in the disposable container, not in
an image layer or the checkout. Allow space on Docker's storage filesystem.

```sh
mkdir -p build && mkdir build/candidate
docker build --platform linux/amd64 --target builder -t websandbox-builder .
docker run --rm -v "$PWD/build/candidate:/out" -e JOBS=4 websandbox-builder
docker build --platform linux/amd64 --target verifier -t websandbox-verifier .
docker run --rm --shm-size=2g -v "$PWD/build/candidate/dist:/candidate:ro" websandbox-verifier
```

The builder defaults to four jobs. The verifier receives only the five
output files from the builder, read-only. It fetches a separate Wild
checkout at the recipe revision and runs the [archive test](#test-an-archive-pair)
with mdBook 0.5.4, Playwright 1.58.2 and Chromium. Both stages need network
access. The pins don't guarantee that upstream build artifacts stay available.

### Measure a candidate on GitHub Actions

Run [WebSandbox release](.github/workflows/candidate.yml) manually with the
default `build` operation and no tag. It builds, packs, verifies and compares
the kits with the binary review on one `ubuntu-24.04` runner **without uploading
anything**. This measures a new candidate, not the files selected for publication.

The build and verification jobs log free bytes before checkout. The
[sampler](.github/candidate.py) starts before Docker image preparation,
after checkout and any draft download. The job summary and log show elapsed times, archive
sizes, and initial and minimum available bytes. The sampler counts each
filesystem once across the workspace, temporary directories and container storage. The
builder marks its current phase in `/out/phase` so the largest observed
drop can be matched to a build step. One-second samples of free space and
Linux `MemAvailable` include other runner activity and can miss short peaks;
they aren't exact compiler memory use or a guarantee that a runner will fit.

### Prepare a reviewed release

The [binary review](THIRD_PARTY.md#binary-distribution) follows what ships,
not a tag or a particular tarball timestamp. To check a local reference build
without modifying or uploading it, run:

```sh
python3 -I release.py review nightly-2026-12-16 build/candidate/dist
```

`review` checks the five files, including the recipe and notice inventory,
and compares both archives with [review.toml](recipes/nightly-2026-12-16/review.toml).
It hashes the actual files by directory, including paths, types, modes and
hard-link targets. The outer compression, timestamps and member order can
vary. The plain payload ID and the builder's per-ELF link results must match
too, including selected runtime archives, glibc input hashes and startup
symbol evidence. Keep the build log. The check assumes trusted builder output;
it can't reconstruct a link trace from a downloaded executable.

If a check fails, inspect the reported recipe, files, directories or native
links against the previous reviewed build. Review the differences and their
distribution obligations before changing the affected entries. Don't copy
digests from a failing run as approval. A missing binary review blocks
publication. `python3 -I tests/promotion.py` exercises the comparison and
[draft checks](.github/draft.py) offline with fixtures and simulated GitHub responses.

**Only with approval to publish**, dispatch [WebSandbox release](.github/workflows/candidate.yml)
from `main` with `operation=publish` and an unused `tag` of the form
`vMAJOR.MINOR.PATCH`. No manual upload or existing draft is needed.

1. Actions builds once at the dispatch commit with the pinned Dockerfile.
   Only a match reuses the review. The workflow records the tag, source commit
   and review file's SHA-256 in `manifest.json`, clears `redistribution_pending`
   and writes `SHA256SUMS`. It stages those two files, the unchanged archives
   and the notice in a new unpublished draft targeting that commit.
2. After checking GitHub's sizes and digests against the build, a fresh runner
   downloads the five assets by ID, authenticates them against the build
   snapshot and runs the [archive test](#test-an-archive-pair). No rebuild,
   repacking or public Actions artifact is involved in verification.
3. Only after verification succeeds does Actions recheck the draft text, tag,
   target, asset IDs, sizes and digests and publish that draft. It stops if
   `main` moved or the tag already exists. Keep the draft and tag untouched:
   the final GitHub read and update are not atomic. If interrupted, inspect
   the release and tag before taking any further action. A new run won't
   replace an existing draft.

### Use the archives

After publication, pin a version rather than `latest`. Set `TAG` to the
published tag and `SUMS_SHA256` to the SHA-256 of `SHA256SUMS` recorded in
the trusted release run and release notes. Download into a new directory:

```sh
gh release download "${TAG:?}" --repo Wireless4024/clumsy-websandbox --dir downloads &&
cd downloads &&
printf '%s  SHA256SUMS\n' "${SUMS_SHA256:?}" | sha256sum --check --strict
```

Use trusted inputs. A checksum checks for corruption, not who built the
archive. From the directory containing the five files, extract into a **new**
directory with GNU tar and `zstd`:

```sh
sha256sum --check --strict SHA256SUMS &&
mkdir kit &&
tar -C kit -xf websandbox-browser.tar.zst &&
tar -C kit -xf websandbox-toolchain-linux-x86_64.tar.zst
```

The archives install disjoint files under `kit/websandbox/`. The browser
archive alone includes the [SDK](#use-the-browser-sdk), a ready-to-serve
`build/payloads/plain/` (compiler, linker and `std`), and the mdBook adapter.
The SDK and adapter are compiled. Building a site needs no npm or bundler.
Keep each kit's `licenses/browser/` or `licenses/host/` directory intact;
open its `index.html` for the applicable texts and source attachments.
With Python 3.12+ and mdBook 0.5.4:

```sh
cd kit/websandbox
python3 -I mdbook.py /path/to/book presets/plain.toml -o /path/to/new-site
```

Add the matching host archive to bake a [preset](#write-a-preset) from a
locked workspace. Use Linux x86-64 with system glibc and zlib compatible with
the builder, and a writable directory with the same path restrictions as a
source build. Have Node.js 22, `zstd`, a native host
linker (`cc`), and rustup with the recipe's nightly installed. Cargo comes
from that nightly; the native compiler, LLVM, WASI linker, sysroots and Node
runner come from the kit. Cargo fetches workspace dependencies on first use.
No Rust sources, full WASI SDK or compiler build cache are needed.

```sh
python3 -I bake.py /path/to/my-crates.toml --workspace /path/to/workspace
python3 -I mdbook.py /path/to/book /path/to/my-crates.toml -o /path/to/another-site
```

The packaged recipe pins the plain payload. The baker copies its verified
compressed blobs, adds the workspace artifacts, then checks the combined
payload in Node. Keep `plain` for the base preset. Serve only the generated
site, **not** the host kit. See [hosting requirements](#use-the-browser-sdk).

### Test an archive pair

From the source checkout, with [the browser test prerequisites](#test-the-built-examples)
and the recipe's locked Wild workspace, run:

```sh
python3 -I tests/release.py dist --workspace build/nightly-2026-12-16/wild
```

The [test](tests/release.py) checks the checksums, extracts into a temporary
directory, builds the plain book with the browser archive alone, checks that
the SDK and plugin declarations reached the site, then bakes
`linker-utils` with the `paste` procedural macro. It runs both books in
Chromium, checks the notices after extraction and on both sites, and
rejects missing notices and mismatched inputs. For a separate
machine, bring the two `presets/linker-utils.*` files with the test script
in the same relative layout and supply the pinned Wild checkout as input.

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
- `notices`: optional path relative to the preset to a UTF-8 text file with
  extra credits, license terms or source instructions for the baked crates.
  Supply it with `packages`, for example `notices = "crate-credits.txt"`.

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

### Review baked crate notices

Every bake with `packages` writes `CRATE-NOTICES.txt` next to `manifest.json`.
The [collector](crate_notices.py) follows the browser libraries and WASI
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
sources separately. The compiler and SDK have their own [binary notices](THIRD_PARTY.md#binary-distribution).

### What a host loads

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

## Use the browser SDK

After building the nightly and baking a preset, stage the JavaScript modules,
Rust entry point, WASI host and Zstandard decoder. [sdk.py](sdk.py) uses the
matching stage 1 Rust compiler and WASI SDK. Keep the toolchain's Cargo
cache: staging resolves Wild's locked target graph offline and checks the
cached crates against the lockfile, including the `zstd-sys` decoder sources.
The staged SDK includes `licenses/` and its file digests in `notices.json`.
Building from source also uses the [locked TypeScript compiler](package-lock.json).
The resulting ES modules and `websandbox.d.ts` and `plugin.d.ts` declarations
ship together. Consumers need neither TypeScript nor a bundler.

```sh
npm ci --ignore-scripts
python3 -I sdk.py nightly-2026-12-16
python3 -I tests/serve.py presets/plain.toml
```

Open `http://127.0.0.1:8000/` to run the [browser check](tests/browser.html).
It downloads the selected payload, exercises its `answer` export and checks
printing, streaming, interactive steps, diagnostics, panics and cancellation.
Look for `PASS`. Substitute another baked preset to test its crates. Use
`-o` with `sdk.py` for a new output directory; the test server accepts
`--sdk`, `--payload` and `--port`.
Run `node tests/output.mjs build/sdk/nightly-2026-12-16` to exercise a
delayed worker notification. For that test alone, without a Rust build,
run `node_modules/.bin/tsc` and `node tests/output.mjs build/js/sdk` instead.

For your own page, serve `build/sdk/nightly-2026-12-16/` as `./sdk/` and a
matching `build/payloads/<preset>/` as `./payload/`. Keep the directory
layouts intact. Use HTTPS or loopback, serve `.js` as JavaScript and `.zst`
as raw files, **not** with `Content-Encoding: zstd`. Serve the page and
workers from the same origin with these headers:

```text
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Embedder-Policy: require-corp
```

The WASI host needs cross-origin isolation, `SharedArrayBuffer`, module
workers and `Atomics.waitAsync`. Importing [websandbox.js](sdk/websandbox.ts)
doesn't fetch the compiler. Call `load` only when the reader wants the
download. A single compiler can run many edits.

```js
import { WebSandbox } from "./sdk/websandbox.js";

const sandbox = await WebSandbox.load("./payload/", {
  onProgress({ loaded, total }) { console.log(loaded, "of", total, "bytes"); },
});
try {
  const result = await sandbox.run('fn main() { println!("Hello from Rust!"); }');
  for (const diagnostic of result.diagnostics) console.log(diagnostic.rendered);
  console.log(result.stdout);
  if (result.trap) console.error(result.trap);
} finally {
  sandbox.close();
}
```

- `load(directory, options?)` resolves the directory relative to the page.
  Progress counts compressed bytes of distinct blobs checked against the
  manifest and unpacked in a worker. Pass an `AbortSignal` as `signal` to
  cancel loading. After loading, use `stop()` or `close()` instead.
  The packaged SDK checks `base.json` against the plain payload ID or the
  base ID of a derived preset before downloading blobs. Keep this file with
  the SDK, including for source builds where it contains `null` (no pin).
  Set `expectedId` to the approved manifest `id` to reject a different
  payload before loading its blobs, for example after a site update.
  By default, fetch uses the browser's HTTP cache. Set `cacheName` to a
  dedicated Cache Storage name to keep verified compressed blobs across page
  loads when storage permits. The SDK rechecks each hit; the host owns consent
  and eviction (`await caches.delete(cacheName)`). No service worker is needed.
- `compile(source, options?)` compiles a Rust 2024 `cdylib` as written. It returns
  `{ code, diagnostics, wasm }`: rustc's exit code, messages and a `Uint8Array`
  you can keep and pass to `WebAssembly.instantiate`, or `null` on failure.
  For a compile-only check with the same entry point and bridge as `run`
  or `simulation`, pass `{ mode: "run" }` or `{ mode: "simulation" }`.
- `run(source, options?)` expects a synchronous `fn main()`. It appends the
  SDK's [entry macro](sdk/main.rs) and runs the module in a fresh worker.
  The bridge is compiled separately so `#![forbid(unsafe_code)]` still works.
  `code` is `null` on compilation failure, `0` on success, `1` for a failure
  returned by `main`, or `101` with `trap` on a Wasm failure. `stdout` combines
  the Rust print macros, including `eprintln!`, and panic messages unless
  [streaming](#live-output) is enabled. If a formatter itself traps, Rust's
  capture buffer can be unavailable. The target has no native console.
  On a trap, `panicked` indicates whether the SDK's Rust panic hook ran.
  Diagnostics include `rendered` text and, where available, `level` and `spans`.
- `simulation(source, options?)` keeps one [interactive program](#interactive-steps)
  alive between calls. Both `run` and `simulation` use the `websandbox` crate
  name for the SDK bridge. Plain `compile(source)` doesn't inject the bridge.
- Both `run` and `simulation` accept an optional synchronous `onWasm(file)`
  callback. It receives an `application/wasm` `Blob` once, as execution
  starts, never on a compile error. This is the same module the worker runs,
  including the bridge. Omit the callback to avoid making a copy.
- Only one job can use a sandbox at a time. `stop()` ends a simulation, even
  between steps, or interrupts a compile or run. Await the pending call's
  `AbortError` before submitting the next job. `close()` releases the workers
  and their memory. Loading errors, failures of the SDK's compiler or snippet
  worker and calls on a busy or closed sandbox reject their promises. If a
  guest thread fails inside the WASI host, the kernel reports a compilation
  failure with diagnostics instead.

Use trusted payloads and examples. Workers keep the page responsive, not
safe from arbitrary code or resource exhaustion. `run` and `simulation` limit
the program's linear memory to 1 GiB, not the compiler's memory. This target
has no general filesystem or threads for snippets. The SDK doesn't wrap
fragments, provide an async executor or edit a book.

### Live output

Pass `onOutput(text)` to receive text during execution. Rust calls
`websandbox::flush()` to deliver buffered output. Printing a newline alone
doesn't flush. The SDK also flushes at return, on a trap and after each step.

```js
await sandbox.run(`fn main() {
    for i in 1..=3 {
        println!("progress: {i}/3");
        websandbox::flush();
    }
}`, { onOutput(text) { console.log(text); } });
```

Chunks are text, not necessarily whole lines. Only the execution worker waits
for the callback or its promise before continuing. Throwing or rejecting ends
the job and rejects the pending call. With a callback the SDK doesn't keep a
second copy of the stream: `run` returns an empty `stdout`.

### Interactive steps

Use `simulation` when controls should affect the next calculation, not just
the display. Rust's `init` runs once and returns a closure that owns the state.
The page decides when to advance and what each number means.

```js
const sim = await sandbox.simulation(`
fn init() -> impl FnMut(&[f64]) -> [f64; 1] {
    let mut position = 0.0;
    move |input| {
        position += input[0];
        [position]
    }
}`, { onOutput(text) { console.log(text); } });
try {
  console.log(await sim.step([2]));    // Float64Array [2]
  console.log(await sim.step([-0.5])); // Float64Array [1.5]
} finally {
  sim.close(); // release this instance, keeping the sandbox available
}
```

`step` snapshots a number array or `Float64Array` (default empty). The closure
receives `&[f64]` and returns a value implementing `AsRef<[f64]>`, such as an
array or `Vec<f64>`. Each frame is copied out of Wasm and transferred to the
page as an independent `Float64Array`. Await each step before starting the
next; overlapping calls reject rather than queue. Use `onOutput` for text
logs, which aren't part of the frame.

`sim.diagnostics` holds compiler messages. Failed compilation rejects with
`error.diagnostics` instead of returning a session. A Wasm trap closes the
simulation and rejects the pending call with `trap`, `stdout` and `diagnostics`.
`sim.close()` cancels a pending step and releases the sandbox.

### Check file sizes for Cloudflare Pages

Run [check_pages.py](check_pages.py) on the final site directory before
uploading it. To check the SDK and a payload before assembling the site:

```sh
python3 -I check_pages.py build/sdk/nightly-2026-12-16 build/payloads/clumsy
```

The [25 MiB limit](https://developers.cloudflare.com/pages/platform/limits/#file-size)
applies to each file as uploaded, not the total payload or the decoded files.
The check lists oversized files and exits nonzero on a violation or read error.
It doesn't split files or impose a limit on builds for other hosts.

## Run examples in mdBook

With mdBook 0.5.4 on `PATH`, [stage the SDK](#use-the-browser-sdk) and
[bake a preset](#bake-a-payload), then try the [example book](tests/book):

```sh
python3 -I mdbook.py tests/book presets/plain.toml -o build/book --pages
python3 -I tests/serve.py --book build/book
```

Open `http://127.0.0.1:8000/`. Substitute a directory containing `book.toml`
and a preset for your own book. [mdbook.py](mdbook.py) runs `mdbook build`
with the remote playground disabled, then adds `websandbox/` and relative
links to the **generated HTML**, not the Markdown. Use the standard HTML
renderer and a new output directory. `--sdk` and `--payload` override the
default staged directories. Rebuild the SDK when the [adapter](mdbook/run-snippets.ts)
or SDK changes. Editing a book's own scripts only requires rebuilding the site.

The adapter verifies the SDK notices under `websandbox/licenses/browser/`
and any [baked crate notices](#review-baked-crate-notices) in the payload.
Each runnable block links to both through **Third-party licenses** at
`websandbox/licenses/`, without downloading the compiler. Keep the applicable
notices accessible in custom deployments too.

Only `rust,runnable` blocks opt in to execution. By default, supply `fn main()` yourself,
optionally hidden with mdBook's `# ` prefix. A book can also supply a
[wrapper for fragments](#book-rendering-hooks).

````markdown
```rust,runnable
# fn main() {
println!("Hello, book!");
# }
```
````

- Other Rust blocks stay read-only. Without isolation or the required
  browser APIs, the code is still readable without the execution controls.
- **Edit** keeps [folded regions](#fold-boilerplate) and shows mdBook's `# `
  lines. **Ctrl+Enter** or **Cmd+Enter** runs the whole example;
  compiler messages link to the editor. **Reset** restores the book's text.
- **Run** asks before loading the SDK or payload. Approval is remembered for
  this book path and payload when local storage is available. **Stop** can
  cancel loading or interrupt the active program. One compiler serves the
  page. **Forget permission** releases it and requests deletion of this
  book's cached blobs and approval. Browser storage is best effort.
- `--pages` writes a root `_headers` file for isolation and immutable blob
  caching, then [checks all file sizes](#check-file-sizes-for-cloudflare-pages).
  It won't overwrite an existing `_headers`. For other hosts use the
  [SDK headers](#use-the-browser-sdk). Review [binary distribution](THIRD_PARTY.md#binary-distribution)
  before publishing a site with a compiler or crates.

### Download a compiled example

After **Run** compiles an example, **Download WASM** saves `example.wasm`
and shows [standalone JavaScript](mdbook/download.ts) for that module. The
download includes your edits, hidden code and any Rust wrapper. It doesn't
compile again. Editing, resetting or starting another run of the same block
removes the old download and instructions.

Use **Copy JS** and save the code as `example.js` beside `example.wasm`.
Serve both files and your page over HTTP(S). No compiler, SDK, npm package
or isolation headers are needed to run these two files.

- For a regular program, put `<script type="module" src="./example.js"></script>`
  in your HTML. The module runs `main` and logs Rust output to the console.
- For a simulation, import `step` from `example.js` in a module. It starts with
  fresh Rust state, not a snapshot of the running simulation. The book's
  renderer isn't part of the download. For [gravity](tests/book/src/index.md#gravity):

  ```js
  import { step } from "./example.js";
  const [height, kicks] = step([1]); // kick once
  const next = step([0]);            // advance the same simulation
  ```

Unlike the book's worker, the copied code runs synchronously after loading.
Use a worker for long calculations. Check the example's license and the
linked **Third-party licenses** before redistributing the module.

### Fold boilerplate

Use standalone Rust comments to collapse parts of a [read-only](tests/book/src/examples/reading.md)
or [runnable](tests/book/src/index.md#focus-on-the-functions) block. The same
markers work in a `.rs` file included by mdBook.

```rust
use std::fmt::Display;
// UNFOLD
fn show(value: impl Display) {
    println!("{value}");
}
// FOLD: Entry point
fn main() {
    show(42);
}
```

Here the reader sees `show` between two expandable sections. `// FOLD` starts
a closed region, optionally named with `// FOLD: label`. `// UNFOLD` resumes
visible code. A leading `UNFOLD` folds from the start; a trailing `FOLD` folds
to the end. Regions are independent, not nested. Inline comments and text in
strings or block comments don't count. Expanding needs no compiler download.

**Edit** starts with the same sections open. Each section has its own text
selection and undo history. Expand one to edit it; closing it keeps the edits.
The book's marker lines stay fixed and count toward source line numbers.
Diagnostic links open the affected section. Where copying is enabled, mdBook's
Copy button and the editor's **Copy all** include the entire source, markers
and all. Folding never changes what the wrapper, compiler or book checker sees.

### Book rendering hooks

All hooks are optional. List trusted, local scripts in `book.toml` in the
order they should run, as in the [example book](tests/book/book.toml):

```toml
[output.html]
additional-js = ["prepare.js", "render.js", "gravity.js"]
```

Each classic script extends `window.websandbox` rather than replacing it.
No plugin is selected by URL. The standalone SDK doesn't import any of them.
For example, instead of the sample [plain Rust wrapper](tests/book/prepare.js),
a book with a [Clumsy payload](presets/clumsy.toml) could use this `prepare.js`:

```js
/** @type {NonNullable<Window["websandbox"]>} */
const tensorBook = window.websandbox ??= {};
tensorBook.prepare = ({ code }) => {
  if (code.classList.contains("raw")) return;
  return {
    prefix: "#[clumsy_tensor::main]\nasync fn main() -> clumsy_tensor::Result<()> {",
    suffix: "Ok(())\n}",
  };
};
```

Now a reader can edit just the body, including `.await` and `?`:

````markdown
```rust,runnable
use clumsy_tensor::Tensor;
let x = Tensor::from_slice(&[40.0_f32, 2.0], &[2])?;
let sum = x.sum(.., false).await?;
println!("{}", sum.get::<f32>(&[])?);
```
````

The [adapter and book checker](mdbook/examples.ts) call `prepare({ code, source })`
synchronously on ordinary fragments. Choose a wrapper using `source` (the current
text, including edits and hidden lines) and the fence classes on `code`. The
[book checker](tests/book.cjs) loads scripts on the index page and parses each
chapter without navigating to it. Use a fence class such as `raw` rather than
`location.pathname` or the live page DOM to distinguish examples.

Return nothing to compile as written. Otherwise the adapter inserts the prefix
and suffix on separate lines, **not** in the editor. Diagnostic links, gutter
marks and `compile_fail` checks use the authored lines; rustc's own text still
shows the compiled file. Errors in the wrapper don't count as errors in the example.

Simulation blocks and explicit crate-level `fn main` skip preparation.
Detection skips comments, literals and nested groups but doesn't expand macros
or evaluate `cfg`. For a macro-generated entry point, the hook above opts out
on `rust,runnable,raw`. The macro or runtime belongs to the book's payload.

Output and simulation hooks share the original `code`, a fresh `view` element
per run and a `signal` aborted when it ends. Use the signal to release controls,
listeners and timers. See [render.js](tests/book/render.js) for the default view.

- `onOutput({ text, view, code, signal })` receives each [live chunk](#live-output),
  even after the text panel's 200,000-character display limit. Returning a
  promise holds the worker until the consumer is ready. **Don't await a new
  step inside `onOutput`**: the current call is still waiting for acknowledgement.
- `simulation({ step, view, code, signal })` drives `rust,runnable,simulation`
  blocks with [an `init` function](#interactive-steps). Await each `step(inputs)`
  and render the returned frame. The program lives until this hook returns,
  its promise settles or the reader presses Stop. The book defines the inputs
  and frame layout. Register `renderers.gravity` for `rust,runnable,simulation,gravity`.
  One matching renderer name overrides `simulation`; multiple matches are an
  error. With no match, a simulation needs the default `simulation` hook.

In [gravity.js](tests/book/gravity.js) a canvas click records a kick. Only the
frame loop calls `await step([kicks])`; overlapping steps reject. The same
[Rust closure](tests/book/src/index.md#gravity) updates its velocity and returns
height and kick count as a `Float64Array`. This needs no new Wasm export and
doesn't interrupt a synchronous `main`.

Plain JavaScript works as-is. To check the sample scripts against the generated
[hook types](sdk/plugin.ts) in the built site, use the checkout's TypeScript:

```sh
node_modules/.bin/tsc --strict --noEmit --allowJs --checkJs --target ES2022 \
  build/book/websandbox/sdk/plugin.d.ts tests/book/*.js
```

### Test the built examples

With Node.js 22, `playwright` available to Node and its Chromium installed:

```sh
python3 -I tests/serve.py --book build/book --test
```

This starts a temporary loopback server and [checks the rendered blocks](tests/book.cjs)
using the site's SDK and payload. Normal examples must exit successfully;
`should_panic` expects the Rust panic hook, `no_run` only compiles, and
`compile_fail` expects a compiler error in the example. These test flags
don't disable the reader's Run button. Simulations are initialized and closed
without guessing inputs or testing the renderer. The command exits nonzero
on failure or if it finds no examples.

For the example book only, also run the [UI check](tests/plugins.cjs) for
download consent, editing and copying folded code, diagnostic links, canvas
clicks, Stop and rerun. It also runs downloaded modules with their copied
JavaScript in a separate page without the SDK:

```sh
python3 -I tests/serve.py --book build/book --test tests/plugins.cjs
```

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
   `bootstrap.toml` uses `@SDK@` for the local WASI SDK and `@CLANG@` for
   the private native toolchain. Keep the Clang pin, resource directory,
   native link driver and archive checks in sync.
4. Build the toolchain. Review its [third-party sources](THIRD_PARTY.md)
   and file-level notices before updating the recipe's `notices/` texts
   and `notices.toml` digests. Check the builder's glibc startup objects
   against the native link traces. Review changed features, exceptions and
   source obligations, not just license names. Remove the copied `review.toml`;
   record a new [binary review](#prepare-a-reviewed-release) for the new kits.
   Keep the workflow and Dockerfile on the same nightly.
5. Retarget a preset and exercise the new nightly's Cargo graph, library
   artifacts and macro loading with a bake. Stage the matching browser SDK
   and run its browser check.

## License

Original clumsy-websandbox work is available under the [MIT License](LICENSE-MIT)
or the [Apache License, Version 2.0](LICENSE-APACHE), at your option. Third-party
material retains its own terms. Keep the [notice](NOTICE.md) and license files
that `sdk.py` stages with the SDK. Review [payload dependencies](THIRD_PARTY.md#binary-distribution)
separately before distributing a compiler or baked crates.

# Build and release WebSandbox

Run these commands from the source checkout. To integrate a published compiler,
use the [archives](README.md#use-the-archives) instead. A local toolchain build
can supply a [payload](payloads.md) and [SDK](sdk.md#stage-from-source) directly;
you don't need to pack a release to test your own site.

## Build one nightly

The [first recipe](../recipes/nightly-2026-12-16/recipe.toml) targets Linux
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

[release.py](../release.py) requires the build's `recipe-sha256.json` to match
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

For the [glibc review](../THIRD_PARTY.md#host-toolchain), keep the build log.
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
[clearance to redistribute the binaries](../THIRD_PARTY.md#binary-distribution).

[notices.py](../notices.py) checks the recipe and collected third-party files
against the [nightly inventory](../recipes/nightly-2026-12-16/notices.toml).
This pins Rust's generated inventories and supplemental file notices, Wild's
target packages, features and license texts, and runtime notices including
the host's glibc license. A missing or changed input stops staging; a matching
inventory is not a legal review.

### Reference build and clean verification

On Linux x86-64 with Docker, the [Dockerfile](../Dockerfile) pins the Node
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

Run [WebSandbox release](../.github/workflows/candidate.yml) manually with the
default `build` operation and no tag. It builds, packs, verifies and compares
the kits with the binary review on one `ubuntu-24.04` runner **without uploading
anything**. This measures a new candidate, not the files selected for publication.

The build and verification jobs log free bytes before checkout. The
[sampler](../.github/candidate.py) starts before Docker image preparation,
after checkout and any draft download. The job summary and log show elapsed times, archive
sizes, and initial and minimum available bytes. The sampler counts each
filesystem once across the workspace, temporary directories and container storage. The
builder marks its current phase in `/out/phase` so the largest observed
drop can be matched to a build step. One-second samples of free space and
Linux `MemAvailable` include other runner activity and can miss short peaks;
they aren't exact compiler memory use or a guarantee that a runner will fit.

### Prepare a reviewed release

The [binary review](../THIRD_PARTY.md#binary-distribution) follows what ships,
not a tag or a particular tarball timestamp. To check a local reference build
without modifying or uploading it, run:

```sh
python3 -I release.py review nightly-2026-12-16 build/candidate/dist
```

`review` checks the five files, including the recipe and notice inventory,
and compares both archives with [review.toml](../recipes/nightly-2026-12-16/review.toml).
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
[draft checks](../.github/draft.py) offline with fixtures and simulated GitHub responses.

**Only with approval to publish**, dispatch [WebSandbox release](../.github/workflows/candidate.yml)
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

### Test an archive pair

From the source checkout, with [the browser test prerequisites](mdbook.md#test-the-built-examples)
and the recipe's locked Wild workspace, run:

```sh
python3 -I tests/release.py dist --workspace build/nightly-2026-12-16/wild
```

The [test](../tests/release.py) checks the checksums, extracts into a temporary
directory, builds the plain book with the browser archive alone, checks that
the SDK and plugin declarations reached the site, then bakes
`linker-utils` with the `paste` procedural macro. It runs both books in
Chromium, checks the notices after extraction and on both sites, and
rejects missing notices and mismatched inputs. For a separate
machine, bring the two `presets/linker-utils.*` files with the test script
in the same relative layout and supply the pinned Wild checkout as input.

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
4. Build the toolchain. Review its [third-party sources](../THIRD_PARTY.md)
   and file-level notices before updating the recipe's `notices/` texts
   and `notices.toml` digests. Check the builder's glibc startup objects
   against the native link traces. Review changed features, exceptions and
   source obligations, not just license names. Remove the copied `review.toml`;
   record a new [binary review](#prepare-a-reviewed-release) for the new kits.
   Keep the workflow and Dockerfile on the same nightly.
5. Retarget a preset and exercise the new nightly's Cargo graph, library
   artifacts and macro loading with a bake. Stage the matching browser SDK
   and run its browser check.

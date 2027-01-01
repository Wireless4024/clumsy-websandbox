# Integrate WebSandbox

WebSandbox has two inputs: the **SDK** runs the compiler and programs in
browser workers; a **payload** supplies the compiler, linker, standard library
and any extra crates. Match the SDK and payload from one build. The browser
doesn't run Cargo, so pick the crates before publishing the site.

## Pick a starting point

| I want to… | Start here | Working example |
| --- | --- | --- |
| Add editable Rust to a book | [mdBook setup, fences and folds](mdbook.md) | [Example chapters](../tests/book/src/index.md) |
| Hide imports but let readers edit them | [Fold boilerplate](mdbook.md#fold-boilerplate) | [Read-only folds](../tests/book/src/examples/reading.md) |
| Supply an async entry point, show output or draw frames | [Book plugins](plugins.md) | [Gravity renderer](../tests/book/gravity.js) |
| Embed a compiler in my own page | [SDK and hosting](sdk.md) | [Browser checks](../tests/browser.html) |
| Save a compiled program for a site without a compiler | [Download WASM and Copy JS](mdbook.md#download-a-compiled-example) | [Gravity step](../tests/book/src/index.md#gravity) |
| Inspect a Clumsy CPU run | [Send a finished trace to Perfetto](perfetto.md) | [Rust and HTML](../examples/perfetto) |
| Make more crates available | [Bake a payload](payloads.md) | [Clumsy preset](../presets/clumsy.toml) |

Start with the [archives](#use-the-archives) if you have them. To build from
source instead, [build one nightly](build.md#build-one-nightly),
[bake a preset](payloads.md) and [stage the SDK](sdk.md#stage-from-source). The
examples and tests in these guides live in the source checkout. Unless a
command changes directory, run it from the checkout root, not `docs/`.

## Check your book's adapter

These guides describe the SDK and adapter in this checkout. If your build pins
[v0.1.0](https://github.com/Wireless4024/clumsy-websandbox/blob/v0.1.0/mdbook/run-snippets.js),
it supports complete programs, `onOutput` and a default `simulation` renderer,
but not folds, `prepare`, named renderers or **Download WASM**. Changing the
Markdown alone won't enable those features. Use a matching kit that contains
them, or stage from source for local testing. Rebuild the site and check
`websandbox/sdk/plugin.d.ts` in the **generated output** for the hooks it supports.

## Use the archives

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
archive alone includes the [SDK](sdk.md), a ready-to-serve
`build/payloads/plain/` (compiler, linker and `std`), and the mdBook adapter.
The SDK and adapter are compiled. Building a site needs no npm or bundler.
Keep each kit's `licenses/browser/` or `licenses/host/` directory intact;
open its `index.html` for the applicable texts and source attachments.
With Python 3.12+ and mdBook 0.5.4:

```sh
cd kit/websandbox
python3 -I mdbook.py /path/to/book presets/plain.toml -o /path/to/new-site
```

Add the matching host archive to bake a [preset](payloads.md#write-a-preset) from a
locked workspace. Use Linux x86-64 with system glibc and zlib compatible with
the builder, and a writable directory with the same [path restrictions](build.md#build-one-nightly)
as a source build. Have Node.js 22, `zstd`, a native host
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
site, **not** the host kit. See [hosting requirements](sdk.md#serve-the-sdk-and-payload).

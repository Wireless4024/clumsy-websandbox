# Run examples in mdBook

## Build a site

Use Python 3.12+ and mdBook 0.5.4 on `PATH`. For an existing integration,
[check your adapter version](README.md#check-your-books-adapter). If you're using the
[browser archive](README.md#use-the-archives), point `mdbook.py` at your
own book. For a source checkout, [bake a preset](payloads.md) and
[stage the SDK](sdk.md#stage-from-source), then try the [example book](../tests/book):

```sh
python3 -I mdbook.py tests/book presets/plain.toml -o build/book --pages
python3 -I tests/serve.py --book build/book
```

Open `http://127.0.0.1:8000/`. Substitute a directory containing `book.toml`
and a preset for your own book. [mdbook.py](../mdbook.py) runs `mdbook build`
with the remote playground disabled, then adds `websandbox/` and relative
links to the **generated HTML**, not the Markdown. Use the standard HTML
renderer and a new output directory. `--sdk` and `--payload` override the
default staged directories. Rebuild the SDK when the [adapter](../mdbook/run-snippets.ts)
or SDK changes. Editing a book's own scripts only requires rebuilding the site.

For a Clumsy book, use `presets/clumsy.toml` and the [Clumsy payload](payloads.md#use-clumsy-tensor).
The [async wrapper](plugins.md#wrap-a-clumsy-fragment) lets readers edit a few
lines of tensor code without writing an entry point in every block.

```sh
python3 -I mdbook.py /path/to/book presets/clumsy.toml -o build/tensor-book
python3 -I tests/serve.py --book build/tensor-book
```

## Deploy the generated site

`--pages` writes a root `_headers` file for isolation and immutable blob
caching, then [checks all file sizes](sdk.md#check-file-sizes-for-cloudflare-pages).
It won't overwrite an existing `_headers`. For other hosts use the
[SDK headers](sdk.md#serve-the-sdk-and-payload). Review [binary distribution](../THIRD_PARTY.md#binary-distribution)
before publishing a site with a compiler or crates.

The adapter verifies the SDK notices under `websandbox/licenses/browser/`
and any [baked crate notices](payloads.md#review-baked-crate-notices) in the payload.
Each runnable block links to both through **Third-party licenses** at
`websandbox/licenses/`, without downloading the compiler. Keep the applicable
notices accessible in custom deployments too.

## Write a chapter

Only `rust,runnable` blocks opt in to execution. Supply `fn main()` yourself,
optionally hidden with mdBook's `# ` prefix. A book can also supply a
[wrapper for fragments](plugins.md#wrap-a-clumsy-fragment).

````markdown
```rust,runnable
# fn main() {
println!("Hello, book!");
# }
```
````

| Fence | Reader sees | Example |
| --- | --- | --- |
| `rust` | Read-only Rust, optionally with expandable regions | [Reading code](../tests/book/src/examples/reading.md) |
| `rust,runnable` | Run and edit a complete program or wrapped fragment | [Fragment](../tests/book/src/index.md#just-a-fragment) |
| `rust,runnable,simulation` | An `init` closure driven by the book's default renderer | [Counter](../tests/book/src/index.md#an-interactive-counter) |
| `rust,runnable,simulation,gravity` | The book's [named renderer](plugins.md#render-a-simulation) for `gravity` | [Gravity](../tests/book/src/index.md#gravity) |

- Without isolation or the required browser APIs, the code is still readable
  without the execution controls.
- **Edit** keeps [folded regions](#fold-boilerplate) and shows mdBook's `# `
  lines. **Ctrl+Enter** or **Cmd+Enter** runs the whole example;
  compiler messages link to the editor. **Reset** restores the book's text.
- **Run** asks before loading the SDK or payload. Approval is remembered for
  this book path and payload when local storage is available. **Stop** can
  cancel loading or interrupt the active program. One compiler serves the
  page. **Forget permission** releases it and requests deletion of this
  book's cached blobs and approval. Browser storage is best effort.

## Download a compiled example

After **Run** compiles an example, **Download WASM** saves `example.wasm`
and shows [standalone JavaScript](../mdbook/download.ts) for that module. The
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
  renderer isn't part of the download. For [gravity](../tests/book/src/index.md#gravity):

  ```js
  import { step } from "./example.js";
  const [height, kicks] = step([1]); // kick once
  const next = step([0]);            // advance the same simulation
  ```

Unlike the book's worker, the copied code runs synchronously after loading.
Use a worker for long calculations. Check the example's license and the
linked **Third-party licenses** before redistributing the module.

## Fold boilerplate

Use standalone Rust comments to collapse parts of a [read-only](../tests/book/src/examples/reading.md)
or [runnable](../tests/book/src/index.md#focus-on-the-functions) block. The same
markers work in a `.rs` file included by mdBook.

````markdown
```rust,runnable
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
````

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

For a shared source file, put the markers in `src/show.rs` and use
`{{#include show.rs}}` inside a Rust fence in `src/chapter.md`. The relative
path starts at the chapter. Use `# ` to hide individual lines in reading mode,
folds for sections readers can expand, and a [plugin](plugins.md) for code
that shouldn't appear in the editor at all.

## Test the built examples

With Node.js 22, `playwright` available to Node and its Chromium installed:

```sh
python3 -I tests/serve.py --book build/book --test
```

This starts a temporary loopback server and [checks the rendered blocks](../tests/book.cjs)
using the site's SDK and payload. Normal examples must exit successfully;
`should_panic` expects the Rust panic hook, `no_run` only compiles, and
`compile_fail` expects a compiler error in the example. These test flags
don't disable the reader's Run button. Simulations are initialized and closed
without guessing inputs or testing the renderer. The command exits nonzero
on failure or if it finds no examples. Use at most one test flag per fence;
`should_panic` is not valid on a simulation. See [the check examples](../tests/book/src/examples/checks.md).

For the example book only, also run the [UI check](../tests/plugins.cjs) for
download consent, editing and copying folded code, diagnostic links, canvas
clicks, Stop and rerun. It also runs downloaded modules with their copied
JavaScript in a separate page without the SDK:

```sh
python3 -I tests/serve.py --book build/book --test tests/plugins.cjs
```

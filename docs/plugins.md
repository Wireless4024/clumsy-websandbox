# Book rendering hooks

[Ordinary programs and folds](mdbook.md#write-a-chapter) need no additional
book scripts. Add a hook only for the behavior your book needs:

| Hook | Purpose | Example |
| --- | --- | --- |
| `prepare` | Wrap a fragment before compiling | [Rust with `?`](../tests/book/prepare.js) |
| `onOutput` | Display progress from the running program | [Last number](../tests/book/render.js) |
| `simulation` | Run a default interactive view | [Counter controls](../tests/book/render.js) |
| `renderers[name]` | Pick a view by fence class | [Gravity canvas](../tests/book/gravity.js) |

## Register scripts

All hooks are optional. List trusted, local scripts in `book.toml` in the
order they should run, as in the [example book](../tests/book/book.toml):

```toml
[output.html]
additional-js = ["prepare.js", "render.js", "gravity.js"]
```

Each classic script extends `window.websandbox` rather than replacing it.
No plugin is selected by URL. The standalone SDK doesn't import any of them.
Put the scripts beside `book.toml` and list only files you provide. For
the following example, `additional-js = ["prepare.js"]` is enough.

## Wrap a Clumsy fragment

With the [Clumsy payload](payloads.md#use-clumsy-tensor), use this `prepare.js`
instead of the sample [plain Rust wrapper](../tests/book/prepare.js):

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
// UNFOLD
let sum = x.sum(.., false).await?;
println!("{}", sum.get::<f32>(&[])?);
```
````

The [fold](mdbook.md#fold-boilerplate) hides setup, not the operation.
Run the example to print `42`. Expand the setup in Edit to change the input.

The [adapter and book checker](../mdbook/examples.ts) call `prepare({ code, source })`
synchronously on ordinary fragments. Choose a wrapper using `source` (the current
text, including edits and hidden lines) and the fence classes on `code`. The
[book checker](../tests/book.cjs) loads scripts on the index page and parses each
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

## Show live output

Output and simulation hooks share the original `code`, a fresh `view` element
per run and a `signal` aborted on Stop **and on normal completion**. Use it to release controls,
listeners and timers. See [render.js](../tests/book/render.js) for the default view.

`onOutput({ text, view, code, signal })` receives each [live chunk](sdk.md#live-output),
even after the text panel's 200,000-character display limit. For example,
put this in `render.js` and register it to show the latest flushed chunk
above the text panel on `rust,runnable,progress` blocks:

```js
/** @type {NonNullable<Window["websandbox"]>} */
const progressBook = window.websandbox ??= {};
progressBook.onOutput = ({ code, view, text }) => {
  if (code.classList.contains("progress")) view.textContent = text;
};
```

Call `websandbox::flush()` in Rust to send progress before the program exits.
A chunk need not end at a newline. Returning a promise holds the worker until
the consumer is ready. **Don't await a new step inside `onOutput`**: the
current call is still waiting for acknowledgement. For arbitrary binary
data, use a [custom Wasm host](perfetto.md), not this text hook.

## Render a simulation

`simulation({ step, view, code, signal })` drives `rust,runnable,simulation`
blocks with [an `init` function](sdk.md#interactive-steps). Await each `step(inputs)`
and render the returned frame. The program lives until this hook returns,
its promise settles or the reader presses Stop. The book defines the inputs
and frame layout. Register `renderers.gravity` for `rust,runnable,simulation,gravity`.
One matching renderer name overrides `simulation`; multiple matches are an
error. With no match, a simulation needs the default `simulation` hook.

In [gravity.js](../tests/book/gravity.js) a canvas click records a kick. Only the
frame loop calls `await step([kicks])`; overlapping steps reject. The same
[Rust closure](../tests/book/src/index.md#gravity) updates its velocity and returns
height and kick count as a `Float64Array`. This needs no new Wasm export and
doesn't interrupt a synchronous `main`.

## Check the hooks

Plain JavaScript works as-is. To check the sample scripts against the generated
[hook types](../sdk/plugin.ts) in the built site, use the checkout's TypeScript:

```sh
node_modules/.bin/tsc --strict --noEmit --allowJs --checkJs --target ES2022 \
  build/book/websandbox/sdk/plugin.d.ts tests/book/*.js
```

# Use the browser SDK

Use the SDK directly when your page owns the editor, output and controls.
For a book, the [mdBook adapter](mdbook.md) handles those for you. If you
have the [browser archive](README.md#use-the-archives), skip straight to
[hosting](#serve-the-sdk-and-payload).

## Stage from source

After [building a nightly](build.md#build-one-nightly) and [baking a preset](payloads.md),
stage the JavaScript modules, Rust entry point, WASI host and Zstandard
decoder. [sdk.py](../sdk.py) uses the
matching stage 1 Rust compiler and WASI SDK. Keep the toolchain's Cargo
cache: staging resolves Wild's locked target graph offline and checks the
cached crates against the lockfile, including the `zstd-sys` decoder sources.
The staged SDK includes `licenses/` and its file digests in `notices.json`.
Building from source also uses the [locked TypeScript compiler](../package-lock.json).
The resulting ES modules and `websandbox.d.ts` and `plugin.d.ts` declarations
ship together. Consumers need neither TypeScript nor a bundler.

```sh
npm ci --ignore-scripts
python3 -I sdk.py nightly-2026-12-16
python3 -I tests/serve.py presets/plain.toml
```

Open `http://127.0.0.1:8000/` to run the [browser check](../tests/browser.html).
It downloads the selected payload, exercises its `answer` export and checks
printing, streaming, interactive steps, diagnostics, panics and cancellation.
Look for `PASS`. Substitute another baked preset to test its crates. Use
`-o` with `sdk.py` for a new output directory; the test server accepts
`--sdk`, `--payload` and `--port`.
Run `node tests/output.mjs build/sdk/nightly-2026-12-16` to exercise a
delayed worker notification. For that test alone, without a Rust build,
run `node_modules/.bin/tsc` and `node tests/output.mjs build/js/sdk` instead.

## Serve the SDK and payload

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
workers and `Atomics.waitAsync`. Importing [websandbox.js](../sdk/websandbox.ts)
doesn't fetch the compiler. Call `load` only when the reader wants the
download. A single compiler can run many edits.

## Run a program

Call this from a module after the user agrees to download the compiler.
Use `run` for a complete `main`, [simulation](#interactive-steps) for a
stateful closure and [`compile` for a custom host](perfetto.md).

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

## SDK reference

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
  SDK's [entry macro](../sdk/main.rs) and runs the module in a fresh worker.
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

## Live output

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

## Interactive steps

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

## Check file sizes for Cloudflare Pages

Run [check_pages.py](../check_pages.py) on the final site directory before
uploading it. To check the SDK and a payload before assembling the site:

```sh
python3 -I check_pages.py build/sdk/nightly-2026-12-16 build/payloads/clumsy
```

The [25 MiB limit](https://developers.cloudflare.com/pages/platform/limits/#file-size)
applies to each file as uploaded, not the total payload or the decoded files.
The check lists oversized files and exits nonzero on a violation or read error.
It doesn't split files or impose a limit on builds for other hosts.

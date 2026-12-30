# clumsy-websandbox

Build a Rust compiler and linker that run **as WebAssembly** and produce
`wasm32-unknown-unknown` modules. Bake them, the standard library and optional
Rust crates into a payload a host can load without Cargo. The
[browser SDK](#use-the-browser-sdk) compiles and runs Rust in a tab, without
a book, a Clumsy checkout or a server that executes code.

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

## Use the browser SDK

After building the nightly and baking a preset, stage the JavaScript modules,
Rust entry point, WASI host and Zstandard decoder. [sdk.py](sdk.py) uses the
matching stage 1 Rust compiler, WASI SDK and Wild's copy of the Zstandard
sources from the toolchain build. No npm install or bundler is needed.

```sh
python3 -I sdk.py nightly-2026-12-16
python3 -I tests/serve.py presets/plain.toml
```

Open `http://127.0.0.1:8000/` to run the [browser check](tests/browser.html).
It downloads the selected payload, exercises its `answer` export and checks
printing, streaming, interactive steps, diagnostics, panics and cancellation.
Look for `PASS`. Substitute another baked preset to test its crates. Use
`-o` with `sdk.py` for a new output directory; the test server accepts
`--sdk`, `--payload` and `--port`.
Run `node tests/output.mjs` to exercise a delayed output notification without
building a toolchain.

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
workers and `Atomics.waitAsync`. Importing [websandbox.js](sdk/websandbox.js)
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
  manifest and unpacked in a worker. Fetch uses the browser's HTTP cache;
  the SDK doesn't install a service worker or persist preferences.
- `compile(source)` compiles a Rust 2024 `cdylib` as written. It returns
  `{ code, diagnostics, wasm }`: rustc's exit code, messages and a `Uint8Array`
  you can keep and pass to `WebAssembly.instantiate`, or `null` on failure.
- `run(source, options?)` expects a synchronous `fn main()`. It appends the
  SDK's [entry macro](sdk/main.rs) and runs the module in a fresh worker.
  The bridge is compiled separately so `#![forbid(unsafe_code)]` still works.
  `code` is `null` on compilation failure, `0` on success, `1` for a failure
  returned by `main`, or `101` with `trap` on a Wasm failure. `stdout` combines
  the Rust print macros, including `eprintln!`, and panic messages unless
  [streaming](#live-output) is enabled. If a formatter itself traps, Rust's
  capture buffer can be unavailable. The target has no native console.
  Diagnostics include `rendered` text and, where available, `level` and `spans`.
- `simulation(source, options?)` keeps one [interactive program](#interactive-steps)
  alive between calls. Both `run` and `simulation` use the `websandbox` crate
  name for the SDK bridge. `compile` doesn't inject the bridge.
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
   Cargo graph, library artifacts and macro loading with a bake. Stage the
   matching browser SDK and run its browser check. Review
   [third-party sources and notices](THIRD_PARTY.md) before distributing binaries.

## License

Original clumsy-websandbox work is available under the [MIT License](LICENSE-MIT)
or the [Apache License, Version 2.0](LICENSE-APACHE), at your option. Third-party
material retains its own terms. Keep the [notice](NOTICE.md) and license files
that `sdk.py` stages with the SDK. Review [payload dependencies](THIRD_PARTY.md#binary-distribution)
separately before distributing a compiler or baked crates.

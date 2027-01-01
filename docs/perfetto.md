# Show a finished Clumsy trace in Perfetto

The [example page](../examples/perfetto/index.html) compiles a fixed
[Rust program](../examples/perfetto/trace.rs) in the browser. It sums 262,144
ones with Clumsy Tensor, then hands one complete `.pftrace` to the existing
Perfetto UI. There is no trace server or live stream. The page also offers the
file for download, even when the viewer can't load.

## Try it locally

From the WebSandbox checkout, use a [staged SDK](sdk.md#stage-from-source) and
a [Clumsy payload](payloads.md#use-clumsy-tensor) from the same build. The
plain payload doesn't contain `clumsy_tensor` or `clumsy_runtime`. Create a
new site directory; `--book` here just serves its `index.html` with the
[compiler isolation headers](sdk.md#serve-the-sdk-and-payload). No mdBook
build is involved.

```sh
mkdir build/perfetto &&
cp examples/perfetto/index.html examples/perfetto/trace.rs build/perfetto/ &&
cp -R build/sdk/nightly-2026-12-16 build/perfetto/sdk &&
cp -R build/payloads/clumsy build/perfetto/payload &&
python3 -I tests/serve.py --book build/perfetto
```

Open `http://127.0.0.1:8000/` in Chromium and choose **Download compiler and run**.
Look for `sum = 262144` and the **Clumsy / Wasm CPU** track. Zoom into `step`
to inspect the input copy, `input ready` marker, reduction and readback.
**Run again** reuses the compiled module with a fresh Wasm instance. Reload
the page after editing the served `trace.rs` to recompile.

## Connect Rust to a page

1. **Compile without a wrapper.** `sandbox.compile(source)` produces a Rust
   `cdylib`. The page supplies `host.now_ms` and `host.trace` when instantiating
   it. The stock `run` worker doesn't supply those imports: `onOutput` is for
   text, and `onWasm` gives you the compiled program, not its results.
2. **Measure, then encode.** The Rust `run` export samples `performance.now()`
   through the clock import. The timestamps are local to this page. Converting
   milliseconds to nanoseconds doesn't increase timer resolution. Durations
   include waits, not compilation or trace encoding. The example manually
   orders begin, end and instant events for one nested host track.
3. **Write to memory.** `write_pftrace(&mut impl Write, …)` emits Perfetto
   [TracePackets](https://github.com/google/perfetto/blob/main/protos/perfetto/trace/trace_packet.proto)
   into a `Vec<u8>`. A native caller could use a file instead. The synchronous
   `trace(ptr, len)` import copies just those bytes from current Wasm memory.
   A borrowed view would outlive the Rust buffer. For a worker, transfer the
   copy to the page with `postMessage` rather than passing a guest pointer.
4. **Open the trace after `run()` returns.** `showTrace` keeps a `Blob` for
   download, waits for `PONG` from the expected iframe **and** origin, then
   transfers the `ArrayBuffer` once. The [embedding protocol](https://perfetto.dev/docs/visualization/embedding-the-ui)
   uses `PING` because the viewer can miss messages sent before it is ready.
   The page creates a new frame on each run.

## Integration limits

- WebSandbox needs cross-origin isolation. The hosted viewer uses a
  [credentialless iframe](https://developer.chrome.com/blog/iframe-credentialless)
  in this example. Browser support and site policy vary. Keep the compiler
  headers; if the handshake times out, use **Download .pftrace** instead.
- The hosted frame can read the trace. Use sample data, or choose a viewer
  you trust before sharing sensitive names and properties. This demo runs a
  short, trusted Wasm export on the page thread. Use a worker for longer jobs.
- This is a small binary export example, **not** automatic fastrace collection,
  a new book hook or a JSONL converter. [Clumsy Tensor #256](https://github.com/Wireless4024/clumsy-tensor/issues/256)
  covers converting real span batches and saved recordings. With a production
  encoder, finish after the root closes and the reporter flushes, then reuse
  the same byte handoff. A batch boundary isn't the end of a trace.

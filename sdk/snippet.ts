// No compiler filesystem here. Read each view synchronously: Wasm can grow
// its memory or reuse a Rust buffer as soon as the import returns.
const decoder = new TextDecoder("utf-8", { ignoreBOM: true });
interface SnippetExports {
  memory: WebAssembly.Memory;
  __websandbox_main(): number;
  __websandbox_step(length: number): void;
  __websandbox_flush(): void;
}

type Start = { wasm: Uint8Array<ArrayBuffer>; ack?: Int32Array<SharedArrayBuffer> };
let guest: SnippetExports;
let ack: Start["ack"];
let input: Float64Array | undefined;
let frame: Float64Array<ArrayBuffer> | undefined;
let stdout: string;
let panicked: boolean;
const websandbox = {
  write(ptr: number, len: number, panic: number) {
    // Only the Rust hook identifies a panic; text and Wasm traps aren't unique to panics.
    if (panic) panicked = true;
    const text = decoder.decode(new Uint8Array(guest.memory.buffer, ptr, len));
    if (!ack) {
      stdout += text;
      return;
    }
    Atomics.store(ack, 0, 0);
    postMessage({ output: text });
    // Only the flag acknowledges this chunk. A previous notify can arrive
    // late if we saw its store before we started waiting.
    while (Atomics.load(ack, 0) === 0) Atomics.wait(ack, 0, 0);
  },
  read(ptr: number, len: number) {
    if (!input) throw new Error("No simulation input");
    new Float64Array(guest.memory.buffer, ptr, len).set(input);
  },
  frame(ptr: number, len: number) {
    frame = new Float64Array(guest.memory.buffer, ptr, len).slice();
  },
};

self.onmessage = async ({ data }: MessageEvent<Start | { input: Float64Array }>) => {
  stdout = "";
  panicked = false;
  try {
    if ("wasm" in data) {
      ack = data.ack;
      const { instance } = await WebAssembly.instantiate(data.wasm, { websandbox });
      guest = instance.exports as WebAssembly.Exports & SnippetExports;
    }
    // A direct Wasm trap bypasses both Rust's panic hook and normal return.
    // Drain any capture that the panic hook hasn't already taken.
    let code = 0;
    try {
      if ("wasm" in data) {
        code = guest.__websandbox_main();
      } else {
        input = data.input;
        guest.__websandbox_step(input.length);
      }
    } finally {
      guest.__websandbox_flush();
    }
    if (frame) postMessage({ frame, stdout }, { transfer: [frame.buffer] });
    else postMessage({ code, stdout });
  } catch (error) {
    postMessage({ code: 101, stdout, trap: String(error), panicked });
  } finally {
    input = frame = undefined;
    stdout = "";
  }
};

// No compiler filesystem here. Read each view synchronously: Wasm can grow
// its memory or reuse a Rust buffer as soon as the import returns.
const decoder = new TextDecoder("utf-8", { ignoreBOM: true });
let instance, ack, input, frame, stdout, panicked;
const websandbox = {
  write(ptr, len, panic) {
    // Only the Rust hook identifies a panic; text and Wasm traps aren't unique to panics.
    if (panic) panicked = true;
    const text = decoder.decode(new Uint8Array(instance.exports.memory.buffer, ptr, len));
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
  read(ptr, len) {
    new Float64Array(instance.exports.memory.buffer, ptr, len).set(input);
  },
  frame(ptr, len) {
    frame = new Float64Array(instance.exports.memory.buffer, ptr, len).slice();
  },
};

self.onmessage = async ({ data }) => {
  stdout = "";
  panicked = false;
  try {
    if (data.wasm) {
      ack = data.ack;
      ({ instance } = await WebAssembly.instantiate(data.wasm, { websandbox }));
    }
    // A direct Wasm trap bypasses both Rust's panic hook and normal return.
    // Drain any capture that the panic hook hasn't already taken.
    let code = 0;
    try {
      if (data.wasm) {
        code = instance.exports.__websandbox_main();
      } else {
        input = data.input;
        instance.exports.__websandbox_step(input.length);
      }
    } finally {
      instance.exports.__websandbox_flush();
    }
    if (frame) postMessage({ frame, stdout }, [frame.buffer]);
    else postMessage({ code, stdout });
  } catch (error) {
    postMessage({ code: 101, stdout, trap: String(error), panicked });
  } finally {
    input = frame = stdout = null;
  }
};

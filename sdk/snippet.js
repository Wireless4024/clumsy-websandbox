// The snippet has no access to the compiler filesystem. Its only host call
// reads UTF-8 from the snippet's own memory, synchronously (see main.rs).
self.onmessage = async ({ data: wasm }) => {
  // Rust sends UTF-8 strings, not files. A leading U+FEFF is program output.
  const decoder = new TextDecoder("utf-8", { ignoreBOM: true });
  let stdout = "";
  try {
    const { instance } = await WebAssembly.instantiate(wasm, {
      websandbox: {
        write(ptr, len) {
          stdout += decoder.decode(new Uint8Array(instance.exports.memory.buffer, ptr, len));
        },
      },
    });
    // A direct Wasm trap bypasses both Rust's panic hook and normal return.
    // Drain any capture that the panic hook hasn't already taken.
    let code;
    try {
      code = instance.exports.__websandbox_main();
    } finally {
      instance.exports.__websandbox_flush();
    }
    postMessage({ code, stdout });
  } catch (error) {
    postMessage({ code: 101, stdout, trap: String(error) });
  }
};

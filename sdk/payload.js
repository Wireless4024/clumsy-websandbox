// Runs off the page thread. One decoder serves all frames; each decoded file
// moves out of its scratch space once and stays in the compiler's filesystem.
import { createBrowserWorker } from "./kernel/browser-host.js";
import { importedMemory, Kernel } from "./kernel/kernel.js";

async function get(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response;
}

async function decoder() {
  const response = await get(new URL("./zstd.wasm", import.meta.url));
  const { instance } = await WebAssembly.instantiate(await response.arrayBuffer());
  const zstd = instance.exports;
  zstd._initialize();
  return (packed, { size, blob }) => {
    const dst = zstd.malloc(size + packed.length);
    if (!dst) throw new Error(`Not enough memory to unpack ${blob}`);
    try {
      const src = dst + size;
      new Uint8Array(zstd.memory.buffer, src, packed.length).set(packed);
      if (zstd.ZSTD_decompress(dst, size, src, packed.length) !== size) {
        throw new Error(`Invalid Zstandard frame or unpacked size: ${blob}`);
      }
      // ZSTD_decompress can grow memory, invalidating earlier views.
      return new Uint8Array(zstd.memory.buffer, dst, size).slice();
    } finally {
      zstd.free(dst);
    }
  };
}

export async function load(directory, progress) {
  const response = await get(new URL("manifest.json", directory), { cache: "no-cache" });
  const manifest = await response.json();
  if (manifest.format !== 1 || manifest.target !== "wasm32-unknown-unknown") {
    throw new Error(`Unsupported payload format ${manifest.format} or target ${manifest.target}`);
  }
  const [unpack, bridge] = await Promise.all([
    decoder(), get(new URL("./libwebsandbox.rlib", import.meta.url)).then((r) => r.arrayBuffer()),
  ]);
  const entries = [...Object.values(manifest.programs), ...Object.values(manifest.files)];
  const queue = new Map(entries.map((entry) => [entry.blob, entry])).values();
  const contents = new Map();
  let loaded = 0;
  progress({ loaded, total: manifest.stored });
  // Bound concurrent downloads: unbounded Promise.all can keep an entire
  // payload's worth of compressed responses alive alongside the decoded files.
  await Promise.all(Array.from({ length: 6 }, async () => {
    for (const entry of queue) {
      const { blob, stored } = entry;
      const url = new URL(`blobs/${blob}`, directory);
      const packed = new Uint8Array(await (await get(url)).arrayBuffer());
      if (packed.length !== stored) throw new Error(`Wrong download size: ${blob}`);
      const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", packed));
      const hex = Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("");
      if (`${hex}.zst` !== blob) throw new Error(`Wrong download hash: ${blob}`);
      contents.set(blob, unpack(packed, entry));
      loaded += stored;
      progress({ loaded, total: manifest.stored });
    }
  }));

  async function program(name) {
    const bytes = contents.get(manifest.programs[name].blob);
    return { limits: importedMemory(bytes), module: await WebAssembly.compile(bytes) };
  }
  const [rustc, linker] = await Promise.all([program("rustc"), program("wasm-ld")]);
  const kernel = new Kernel({ createWorker: createBrowserWorker, programs: { "wasm-ld": linker } });
  kernel.fs.writeFile("/sdk/libwebsandbox.rlib", new Uint8Array(bridge));
  for (const [path, file] of Object.entries(manifest.files)) {
    kernel.fs.writeFile(path, contents.get(file.blob));
  }
  return { kernel, rustc, manifest };
}

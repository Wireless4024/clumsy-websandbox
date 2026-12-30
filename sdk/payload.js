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

async function verified(response, { stored, blob }) {
  const packed = new Uint8Array(await response.arrayBuffer());
  if (packed.length !== stored) throw new Error(`Wrong download size: ${blob}`);
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", packed));
  const hex = Array.from(hash, byte => byte.toString(16).padStart(2, "0")).join("");
  if (`${hex}.zst` !== blob) throw new Error(`Wrong download hash: ${blob}`);
  return packed;
}

// HTTP caches may skip the largest files. Cache Storage is optional and
// never a source of trust: recheck cached bytes against the current manifest.
async function readBlob(url, entry, cache) {
  if (cache) {
    try {
      const response = await cache.match(url);
      if (response) return await verified(response, entry);
    } catch { /* unreadable or corrupt: replace from the network */ }
  }
  const packed = await verified(await get(url, cache ? { cache: "no-store" } : undefined), entry);
  if (cache) {
    try { await cache.put(url, new Response(packed)); } catch { /* quota is best effort */ }
  }
  return packed;
}

export async function load({ directory, cacheName, expectedId }, progress) {
  const [manifest, base] = await Promise.all([
    new URL("manifest.json", directory), new URL("./base.json", import.meta.url),
  ].map(async url => (await get(url, { cache: "no-cache" })).json()));
  if (manifest.format !== 1 || manifest.target !== "wasm32-unknown-unknown") {
    throw new Error(`Unsupported payload format ${manifest.format} or target ${manifest.target}`);
  }
  if ((base !== null || manifest.base !== undefined) && base !== (manifest.base ?? manifest.id)) {
    throw new Error("Payload does not match the packaged browser SDK");
  }
  // The page can outlive a deployment. Never start a different download
  // under the reader's approval for the version shown on that page.
  if (expectedId !== undefined && manifest.id !== expectedId) {
    throw new Error("The compiler payload changed. Reload the page before running this example.");
  }
  const [unpack, bridge] = await Promise.all([
    decoder(), get(new URL("./libwebsandbox.rlib", import.meta.url)).then((r) => r.arrayBuffer()),
  ]);
  let cache;
  if (cacheName) {
    try { cache = await caches.open(cacheName); } catch { /* storage disabled */ }
  }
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
      const packed = await readBlob(url, entry, cache);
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

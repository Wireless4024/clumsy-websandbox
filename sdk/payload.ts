// Runs off the page thread. One decoder serves all frames; each decoded file
// moves out of its scratch space once and stays in the compiler's filesystem.
import { createBrowserWorker } from "./kernel/browser-host.js";
import { importedMemory, Kernel } from "./kernel/kernel.js";
import type { LoadOptions } from "./websandbox.js";

interface Entry { blob: string; size: number; stored: number }
interface Manifest {
  id: string;
  base?: string;
  format: number;
  target: string;
  stored: number;
  source: string;
  output: string;
  args: string[];
  env: Record<string, string>;
  programs: Record<string, Entry>;
  files: Record<string, Entry>;
}

interface Decoder {
  memory: WebAssembly.Memory;
  _initialize(): void;
  malloc(size: number): number;
  free(ptr: number): void;
  ZSTD_decompress(dst: number, size: number, src: number, length: number): number;
}

async function get(url: URL, options?: RequestInit) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response;
}

async function decoder() {
  const response = await get(new URL("./zstd.wasm", import.meta.url));
  const { instance } = await WebAssembly.instantiate(await response.arrayBuffer());
  const zstd = instance.exports as WebAssembly.Exports & Decoder;
  zstd._initialize();
  return (packed: Uint8Array, { size, blob }: Entry) => {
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

async function verified(response: Response, { stored, blob }: Entry) {
  const packed = new Uint8Array(await response.arrayBuffer());
  if (packed.length !== stored) throw new Error(`Wrong download size: ${blob}`);
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", packed));
  const hex = Array.from(hash, byte => byte.toString(16).padStart(2, "0")).join("");
  if (`${hex}.zst` !== blob) throw new Error(`Wrong download hash: ${blob}`);
  return packed;
}

// HTTP caches may skip the largest files. Cache Storage is optional and
// never a source of trust: recheck cached bytes against the current manifest.
async function readBlob(url: URL, entry: Entry, cache?: Cache) {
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

export async function load(
  { directory, cacheName, expectedId }: { directory: string } & Pick<LoadOptions, "cacheName" | "expectedId">,
  progress: NonNullable<LoadOptions["onProgress"]>,
) {
  const json = async (url: URL) => (await get(url, { cache: "no-cache" })).json();
  const [manifest, base]: [Manifest, string | null] = await Promise.all([
    json(new URL("manifest.json", directory)), json(new URL("./base.json", import.meta.url)),
  ]);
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
  let cache: Cache | undefined;
  if (cacheName) {
    try { cache = await caches.open(cacheName); } catch { /* storage disabled */ }
  }
  const entries = [...Object.values(manifest.programs), ...Object.values(manifest.files)];
  const queue = new Map(entries.map((entry) => [entry.blob, entry])).values();
  const contents = new Map<string, Uint8Array<ArrayBuffer>>();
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

  // The queue above contains every program and file and has drained successfully.
  const bytesOf = (entry: Entry) => contents.get(entry.blob)!;
  async function program(name: string) {
    const bytes = bytesOf(manifest.programs[name]);
    return { limits: importedMemory(bytes), module: await WebAssembly.compile(bytes) };
  }
  const [rustc, linker] = await Promise.all([program("rustc"), program("wasm-ld")]);
  const kernel = new Kernel({ createWorker: createBrowserWorker, programs: { "wasm-ld": linker } });
  kernel.fs.writeFile("/sdk/libwebsandbox.rlib", new Uint8Array(bridge));
  for (const [path, file] of Object.entries(manifest.files)) {
    kernel.fs.writeFile(path, bytesOf(file));
  }
  return { kernel, rustc, manifest };
}

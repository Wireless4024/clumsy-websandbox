/** One baked compiler per sandbox. Importing this module downloads no payload. */
export class WebSandbox {
  #worker;
  #pending;

  /** Load a payload directory relative to the page, not the SDK installation. */
  static async load(directory, { onProgress } = {}) {
    if (!globalThis.crossOriginIsolated || typeof SharedArrayBuffer === "undefined") {
      throw new Error("WebSandbox requires cross-origin isolation (COOP and COEP headers)");
    }
    if (typeof Worker === "undefined" || typeof Atomics.waitAsync !== "function") {
      throw new Error("WebSandbox requires Web Workers and Atomics.waitAsync");
    }
    const url = new URL(directory, document.baseURI);
    if (!url.pathname.endsWith("/")) url.pathname += "/";
    const sandbox = new WebSandbox();
    try {
      await sandbox.#request({ load: url.href }, onProgress);
      return sandbox;
    } catch (error) {
      sandbox.close();
      throw error;
    }
  }

  constructor() {
    const worker = this.#worker = new Worker(new URL("./compiler.js", import.meta.url), { type: "module" });
    worker.onerror = (event) => this.#close(new Error(event.message || "Compiler worker failed"));
    worker.onmessageerror = () => this.#close(new Error("Invalid compiler worker message"));
    worker.onmessage = ({ data }) => {
      const pending = this.#pending;
      if (!pending) return;
      if (data.progress) {
        try {
          pending.onProgress?.(data.progress);
        } catch (error) {
          this.#close(error);
        }
        return;
      }
      this.#pending = null;
      if (data.stopped) pending.reject(new DOMException("Stopped", "AbortError"));
      else if (data.error) pending.reject(new Error(data.error));
      else pending.resolve(data.result);
    };
  }

  async #request(message, onProgress) {
    if (!this.#worker) throw new Error("WebSandbox is closed");
    if (this.#pending) throw new Error("WebSandbox is busy");
    this.#worker.postMessage(message);
    return new Promise((resolve, reject) => {
      this.#pending = { resolve, reject, onProgress };
    });
  }

  /** Compile an unmodified Rust cdylib. The caller owns the returned Wasm bytes. */
  compile(source) {
    return this.#request({ source, run: false });
  }

  /** Compile a Rust program with fn main() and run it in a fresh worker. */
  run(source) {
    return this.#request({ source, run: true });
  }

  /** Interrupt the current compile or run. Wait for its rejection before reusing the sandbox. */
  stop() {
    if (this.#pending) this.#worker.postMessage({ stop: true });
  }

  /** Release the compiler, its filesystem and any active workers. */
  close() {
    this.#close(new DOMException("WebSandbox closed", "AbortError"));
  }

  #close(reason) {
    this.#worker?.terminate();
    this.#worker = null;
    this.#pending?.reject(reason);
    this.#pending = null;
  }
}

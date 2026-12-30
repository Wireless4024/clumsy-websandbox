/** One baked compiler per sandbox. Importing this module downloads no payload. */
export class WebSandbox {
  #worker;
  #pending;
  #execution;

  /** Load a payload directory relative to the page, not the SDK installation. */
  static async load(directory, { onProgress, signal, cacheName, expectedId } = {}) {
    signal?.throwIfAborted();
    if (!globalThis.crossOriginIsolated || typeof SharedArrayBuffer === "undefined") {
      throw new Error("WebSandbox requires cross-origin isolation (COOP and COEP headers)");
    }
    if (typeof Worker === "undefined" || typeof Atomics.waitAsync !== "function") {
      throw new Error("WebSandbox requires Web Workers and Atomics.waitAsync");
    }
    const url = new URL(directory, document.baseURI);
    if (!url.pathname.endsWith("/")) url.pathname += "/";
    const sandbox = new WebSandbox();
    const abort = () => sandbox.#close(signal.reason);
    signal?.addEventListener("abort", abort, { once: true });
    try {
      await sandbox.#request({ load: { directory: url.href, cacheName, expectedId } }, onProgress);
      return sandbox;
    } catch (error) {
      sandbox.close();
      throw error;
    } finally {
      signal?.removeEventListener("abort", abort);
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
      if (pending.stopped || data.stopped) pending.reject(new DOMException("Stopped", "AbortError"));
      else if (data.error) pending.reject(new Error(data.error));
      else pending.resolve(data.result);
    };
  }

  async #request(message, onProgress) {
    if (!this.#worker) throw new Error("WebSandbox is closed");
    if (this.#pending || this.#execution) throw new Error("WebSandbox is busy");
    this.#worker.postMessage(message);
    return new Promise((resolve, reject) => {
      this.#pending = { resolve, reject, onProgress };
    });
  }

  /** Compile without execution, optionally including the same bridge as run or simulation. */
  compile(source, { mode } = {}) {
    if (mode !== undefined && mode !== "run" && mode !== "simulation") {
      return Promise.reject(new TypeError("Invalid program mode"));
    }
    return this.#request({ source, mode });
  }

  /** Compile and run main once. An optional consumer takes ownership of text output. */
  run(source, { onOutput } = {}) {
    return this.#program(source, "run", onOutput);
  }

  /** Initialize one Rust closure and keep its worker alive between step calls. */
  simulation(source, { onOutput } = {}) {
    return this.#program(source, "simulation", onOutput);
  }

  async #program(source, mode, onOutput) {
    if (onOutput !== undefined && typeof onOutput !== "function") throw new TypeError("Expected an output callback");
    const { wasm, diagnostics } = await this.compile(source, { mode });
    if (!wasm) {
      if (mode === "run") return { diagnostics, code: null, stdout: "" };
      throw Object.assign(new Error("Simulation compilation failed"), { diagnostics });
    }

    const execution = this.#execution = new Execution(onOutput, () => { this.#execution = null; });
    const initial = await execution.start(wasm);
    if (mode === "run") {
      execution.close();
      return { diagnostics, ...initial };
    }
    function check(result) {
      if (result.trap) {
        execution.close();
        throw Object.assign(new Error(result.stdout || result.trap), { diagnostics, ...result });
      }
      return result.frame;
    }
    check(initial);
    return {
      diagnostics,
      async step(input = []) { return check(await execution.step(input)); },
      close() { execution.close(); },
    };
  }

  /** Interrupt compilation, a run or an entire simulation, including an idle one. */
  stop() {
    this.#execution?.close();
    if (this.#pending) {
      // A successful compile may already be in transit. Drain its reply but
      // don't start a new execution worker after the caller has stopped it.
      this.#pending.stopped = true;
      this.#worker.postMessage({ stop: true });
    }
  }

  /** Release the compiler, its filesystem and any active workers. */
  close() {
    this.#close(new DOMException("WebSandbox closed", "AbortError"));
  }

  #close(reason) {
    this.#execution?.close(reason);
    this.#worker?.terminate();
    this.#worker = null;
    this.#pending?.reject(reason);
    this.#pending = null;
  }
}

// The page owns both workers. Transfer the module once, then exchange frames
// directly with its instance without routing them through the compiler.
class Execution {
  #worker;
  #release;
  #pending;
  #ack;

  constructor(onOutput, release) {
    this.#release = release;
    if (onOutput) this.#ack = new Int32Array(new SharedArrayBuffer(4));
    const worker = this.#worker = new Worker(new URL("./snippet.js", import.meta.url), { type: "module" });
    worker.onerror = (event) => this.close(new Error(event.message || "Snippet worker failed"));
    worker.onmessageerror = () => this.close(new Error("Invalid snippet worker message"));
    worker.onmessage = async ({ data }) => {
      if (!this.#pending) return;
      if (data.output !== undefined) {
        try {
          await onOutput(data.output);
          Atomics.store(this.#ack, 0, 1);
          Atomics.notify(this.#ack, 0);
        } catch (error) {
          this.close(error);
        }
        return;
      }
      this.#pending.resolve(data);
      this.#pending = null;
    };
  }

  start(wasm) {
    return this.#request({ wasm, ack: this.#ack }, wasm.buffer);
  }

  step(values) {
    if (!Array.isArray(values) && !(values instanceof Float64Array)) throw new TypeError("Expected numeric inputs");
    // Snapshot only the supplied view, never detach the caller's buffer.
    const input = new Float64Array(values);
    return this.#request({ input }, input.buffer);
  }

  #request(message, buffer) {
    if (!this.#worker) throw new Error("Simulation is closed");
    if (this.#pending) throw new Error("Simulation is busy");
    return new Promise((resolve, reject) => {
      this.#pending = { resolve, reject };
      try {
        this.#worker.postMessage(message, [buffer]);
      } catch (error) {
        this.close(error);
      }
    });
  }

  close(reason = new DOMException("Stopped", "AbortError")) {
    if (!this.#worker) return;
    this.#worker.terminate();
    this.#worker = null;
    this.#pending?.reject(reason);
    this.#pending = null;
    this.#release();
  }
}

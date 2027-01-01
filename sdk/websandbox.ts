import type { CompilerRequest, CompilerReply } from "./compiler.js";

export type ProgramMode = "run" | "simulation";

export interface Diagnostic {
  rendered: string;
  level?: string;
  spans?: { file_name: string; line_start: number; line_end: number; is_primary: boolean }[];
}

export interface CompileResult {
  code: number;
  diagnostics: Diagnostic[];
  wasm: Uint8Array<ArrayBuffer> | null;
}

export interface RunResult {
  diagnostics: Diagnostic[];
  /** null for compilation failure, 0 for success, 1 for failure or 101 for a trap. */
  code: number | null;
  stdout: string;
  trap?: string;
  panicked?: boolean;
}

export interface Simulation {
  diagnostics: Diagnostic[];
  /** Wait for the previous step before submitting more input. */
  step(input?: readonly number[] | Float64Array): Promise<Float64Array<ArrayBuffer>>;
  close(): void;
}

export interface LoadProgress { loaded: number; total: number }

export interface LoadOptions {
  signal?: AbortSignal;
  cacheName?: string;
  expectedId?: string;
  onProgress?(progress: LoadProgress): void;
}

export interface RunOptions {
  /** Receive an immutable snapshot of the compiled program as execution starts. */
  onWasm?(file: Blob): void;
  /** Chunks need not be lines. Execution waits for the consumer. */
  onOutput?(text: string): void | Promise<void>;
}

interface Pending<T> {
  resolve(value: T): void;
  reject(error: unknown): void;
}

/** One baked compiler per sandbox. Importing this module downloads no payload. */
export class WebSandbox {
  #worker: Worker | null;
  #pending: Pending<CompileResult | null> & { stopped?: boolean; onProgress?: LoadOptions["onProgress"] } | null = null;
  #execution: Execution | null = null;

  /** Load a payload directory relative to the page, not the SDK installation. */
  static async load(directory: string | URL, { onProgress, signal, cacheName, expectedId }: LoadOptions = {}) {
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
    const abort = () => sandbox.#close(signal?.reason);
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

  private constructor() {
    const worker = this.#worker = new Worker(new URL("./compiler.js", import.meta.url), { type: "module" });
    worker.onerror = (event) => this.#close(new Error(event.message || "Compiler worker failed"));
    worker.onmessageerror = () => this.#close(new Error("Invalid compiler worker message"));
    worker.onmessage = ({ data }: MessageEvent<CompilerReply>) => {
      const pending = this.#pending;
      if (!pending) return;
      if ("progress" in data) {
        try {
          pending.onProgress?.(data.progress);
        } catch (error) {
          this.#close(error);
        }
        return;
      }
      this.#pending = null;
      if (pending.stopped || "stopped" in data) pending.reject(new DOMException("Stopped", "AbortError"));
      else if ("error" in data) pending.reject(new Error(data.error));
      else pending.resolve(data.result);
    };
  }

  async #request(message: CompilerRequest, onProgress?: LoadOptions["onProgress"]) {
    if (!this.#worker) throw new Error("WebSandbox is closed");
    if (this.#pending || this.#execution) throw new Error("WebSandbox is busy");
    this.#worker.postMessage(message);
    return new Promise<CompileResult | null>((resolve, reject) => {
      this.#pending = { resolve, reject, onProgress };
    });
  }

  /** Compile without execution, optionally including the same bridge as run or simulation. */
  async compile(source: string, { mode }: { mode?: ProgramMode } = {}): Promise<CompileResult> {
    if (mode !== undefined && mode !== "run" && mode !== "simulation") {
      throw new TypeError("Invalid program mode");
    }
    const result = await this.#request({ source, mode });
    if (!result) throw new Error("Missing compilation result");
    return result;
  }

  /** Compile and run main once. An optional consumer takes ownership of text output. */
  run(source: string, options: RunOptions = {}): Promise<RunResult> {
    return this.#program(source, "run", options);
  }

  /** Initialize one Rust closure and keep its worker alive between step calls. */
  simulation(source: string, options: RunOptions = {}): Promise<Simulation> {
    return this.#program(source, "simulation", options);
  }

  #program(source: string, mode: "run", options: RunOptions): Promise<RunResult>;
  #program(source: string, mode: "simulation", options: RunOptions): Promise<Simulation>;
  async #program(source: string, mode: ProgramMode, { onOutput, onWasm }: RunOptions): Promise<RunResult | Simulation> {
    if (onWasm !== undefined && typeof onWasm !== "function") throw new TypeError("Expected a Wasm callback");
    if (onOutput !== undefined && typeof onOutput !== "function") throw new TypeError("Expected an output callback");
    const { wasm, diagnostics } = await this.compile(source, { mode });
    if (!wasm) {
      if (mode === "run") return { diagnostics, code: null, stdout: "" };
      throw Object.assign(new Error("Simulation compilation failed"), { diagnostics });
    }

    // Transferring the buffer detaches it. Only callers offering a download
    // need a snapshot. Notify once the worker is busy so Stop still works.
    const file = onWasm && new Blob([wasm], { type: "application/wasm" });
    const execution = this.#execution = new Execution(onOutput, () => { this.#execution = null; });
    const started = execution.start(wasm);
    if (onWasm && file) {
      try { onWasm(file); } catch (error) { execution.close(error); }
    }
    const initial = await started;
    if ("frame" in initial) {
      execution.close();
      throw new Error("Unexpected frame during initialization");
    }
    if (mode === "run") {
      execution.close();
      return { diagnostics, ...initial };
    }
    function check(result: Exit) {
      if (result.trap) {
        execution.close();
        throw Object.assign(new Error(result.stdout || result.trap), { diagnostics, ...result });
      }
    }
    check(initial);
    return {
      diagnostics,
      async step(input = []) {
        const result = await execution.step(input);
        if ("frame" in result) return result.frame;
        check(result);
        execution.close();
        throw new Error("Simulation returned no frame");
      },
      close() { execution.close(); },
    };
  }

  /** Interrupt compilation, a run or an entire simulation, including an idle one. */
  stop() {
    this.#execution?.close();
    if (this.#pending && this.#worker) {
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

  #close(reason: unknown) {
    this.#execution?.close(reason);
    this.#worker?.terminate();
    this.#worker = null;
    this.#pending?.reject(reason);
    this.#pending = null;
  }
}

// The page owns both workers. Transfer the module once, then exchange frames
// directly with its instance without routing them through the compiler.
type Exit = { code: number; stdout: string; trap?: string; panicked?: boolean };
type Reply = Exit | { frame: Float64Array<ArrayBuffer>; stdout: string };

class Execution {
  #worker: Worker | null;
  #release: () => void;
  #pending: Pending<Reply> | null = null;
  #ack?: Int32Array<SharedArrayBuffer>;

  constructor(onOutput: RunOptions["onOutput"], release: () => void) {
    this.#release = release;
    if (onOutput) this.#ack = new Int32Array(new SharedArrayBuffer(4));
    const worker = this.#worker = new Worker(new URL("./snippet.js", import.meta.url), { type: "module" });
    worker.onerror = (event) => this.close(new Error(event.message || "Snippet worker failed"));
    worker.onmessageerror = () => this.close(new Error("Invalid snippet worker message"));
    worker.onmessage = async ({ data }: MessageEvent<Reply | { output: string }>) => {
      if (!this.#pending) return;
      if ("output" in data) {
        try {
          if (!onOutput || !this.#ack) throw new Error("Unexpected output without a consumer");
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

  start(wasm: Uint8Array<ArrayBuffer>) {
    return this.#request({ wasm, ack: this.#ack }, wasm.buffer);
  }

  step(values: readonly number[] | Float64Array) {
    if (!Array.isArray(values) && !(values instanceof Float64Array)) throw new TypeError("Expected numeric inputs");
    // Snapshot only the supplied view, never detach the caller's buffer.
    const input = new Float64Array(values);
    return this.#request({ input }, input.buffer);
  }

  #request(message: object, buffer: ArrayBuffer) {
    const worker = this.#worker;
    if (!worker) throw new Error("Simulation is closed");
    if (this.#pending) throw new Error("Simulation is busy");
    return new Promise<Reply>((resolve, reject) => {
      this.#pending = { resolve, reject };
      try {
        worker.postMessage(message, [buffer]);
      } catch (error) {
        this.close(error);
      }
    });
  }

  close(reason: unknown = new DOMException("Stopped", "AbortError")) {
    if (!this.#worker) return;
    this.#worker.terminate();
    this.#worker = null;
    this.#pending?.reject(reason);
    this.#pending = null;
    this.#release();
  }
}

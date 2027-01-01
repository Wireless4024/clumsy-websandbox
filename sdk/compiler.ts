import { load } from "./payload.js";
import type { CompileResult, Diagnostic, LoadProgress, ProgramMode } from "./websandbox.js";

export type CompilerRequest = { load: Parameters<typeof load>[0] } | { source: string; mode?: ProgramMode };
export type CompilerReply = { progress: LoadProgress } | { result: CompileResult | null } |
  { stopped: true } | { error: string };

// This module runs in a dedicated worker, not the DOM window.
declare function postMessage(message: CompilerReply, options?: StructuredSerializeOptions): void;

let compiler: Awaited<ReturnType<typeof load>>;
let stop: (() => void) | null;
const stopped = new DOMException("Stopped", "AbortError");

function diagnostic(line: string): Diagnostic {
  // The kernel and linker can write plain text alongside rustc's JSON.
  try {
    const json = JSON.parse(line);
    if (json?.rendered) return json;
  } catch { /* plain text */ }
  return { rendered: line + "\n" };
}

async function compile(source: string, mode?: ProgramMode): Promise<CompileResult> {
  if (typeof source !== "string") throw new TypeError("Expected Rust source text");
  const { kernel, rustc, manifest } = compiler;
  const args = ["rustc", ...manifest.args, "--error-format=json"];
  if (mode) {
    const entry = mode === "simulation" ? "simulation, init" : "run, main";
    source += `\n::websandbox::entry!(${entry});`;
    args.push("--extern", "websandbox=/sdk/libwebsandbox.rlib", "-Clink-arg=--max-memory=1073741824");
  }
  const decoder = new TextDecoder();
  let output = "";
  const collect = (bytes: Uint8Array) => { output += decoder.decode(bytes, { stream: true }); };
  kernel.fs.writeFile(manifest.source, source);
  try {
    const proc = kernel.spawn(rustc, { args, env: manifest.env, stdout: collect, stderr: collect });
    let cancelled = false;
    stop = () => {
      cancelled = true;
      kernel.kill(proc);
    };
    const code = await proc.exited;
    if (cancelled) throw stopped;
    const diagnostics = (output + decoder.decode()).split("\n").filter(Boolean).map(diagnostic);
    const wasm = code === 0 ? kernel.fs.readFile(manifest.output) : null;
    if (code === 0 && !wasm) throw new Error("rustc did not produce a module");
    return { code, diagnostics, wasm };
  } finally {
    // A stopped rustc can leave partial objects. Keep only the baked inputs.
    kernel.fs.remove("/work");
    kernel.fs.remove("/tmp");
  }
}

self.onmessage = async ({ data }: MessageEvent<CompilerRequest | { stop: true }>) => {
  if ("stop" in data) {
    stop?.();
    return;
  }
  try {
    if ("load" in data) {
      compiler = await load(data.load, (progress) => postMessage({ progress }));
      postMessage({ result: null });
      return;
    }
    const result = await compile(data.source, data.mode);
    postMessage({ result }, { transfer: result.wasm ? [result.wasm.buffer] : [] });
  } catch (error) {
    postMessage(error === stopped ? { stopped: true } : { error: String(error) });
  } finally {
    stop = null;
  }
};

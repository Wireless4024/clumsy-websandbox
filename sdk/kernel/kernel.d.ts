// The subset of the external browser-kernel API used by the compiler worker.
export function importedMemory(bytes: Uint8Array): unknown;
interface Program { module: WebAssembly.Module; limits: unknown }
interface Process { exited: Promise<number> }
type Write = (bytes: Uint8Array) => void;

export class Kernel {
  constructor(options: { createWorker: () => unknown; programs: Record<string, Program> });
  fs: {
    writeFile(path: string, contents: string | Uint8Array): void;
    readFile(path: string): Uint8Array<ArrayBuffer> | null;
    remove(path: string): void;
  };
  spawn(program: Program, options: {
    args: string[]; env: Record<string, string>; stdout: Write; stderr: Write;
  }): Process;
  kill(process: Process): void;
}

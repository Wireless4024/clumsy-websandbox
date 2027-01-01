import type { ProgramMode } from "./sdk/websandbox.js";
import { copyButton, highlight } from "./code.js";

// Standalone counterparts of sdk/snippet.ts. Read memory at each call (it can
// grow) and snapshot each frame before the next step reuses the Rust buffer.
const simulationIO = `
    read(ptr, len) {
      new Float64Array(wasm.memory.buffer, ptr, len).set(input);
    },
    frame(ptr, len) {
      output = new Float64Array(wasm.memory.buffer, ptr, len).slice();
    },`;

const simulationStep = `

// Supply the numbers your Rust closure expects, e.g. step([1]).
export function step(values = []) {
  input = values;
  try {
    wasm.__websandbox_step(values.length);
    return output;
  } finally {
    input = output = undefined;
    wasm.__websandbox_flush();
  }
}`;

function javascript(filename: string, simulation: boolean) {
  return `const url = new URL("./${filename}", import.meta.url);
const response = await fetch(url);
if (!response.ok) throw new Error("Wasm download failed: " + response.status);

const decoder = new TextDecoder("utf-8", { ignoreBOM: true });
${simulation ? "let input, output;\n" : ""}const { instance } = await WebAssembly.instantiate(await response.arrayBuffer(), {
  websandbox: {
    write(ptr, len, panic) {
      const bytes = new Uint8Array(wasm.memory.buffer, ptr, len);
      const text = decoder.decode(bytes);
      if (panic) console.error(text);
      else console.log(text);
    },${simulation ? simulationIO : ""}
  },
});

const wasm = instance.exports;
try {
  if (wasm.__websandbox_main() !== 0) throw new Error("Rust returned an error");
} finally {
  wasm.__websandbox_flush();
}${simulation ? simulationStep : ""}`;
}

export function usage(filename: string, mode: ProgramMode) {
  const panel = document.createElement("details");
  panel.className = "snippet-usage";
  const summary = document.createElement("summary");
  summary.textContent = "Use this WASM in JavaScript";
  const hint = document.createElement("p");
  const simulation = mode === "simulation";
  const example = document.createElement("code");
  example.textContent = simulation ? 'import { step } from "./example.js";'
    : '<script type="module" src="./example.js"></script>';
  hint.append(`Save as example.js beside ${filename}. Serve both over HTTP(S). `,
    simulation ? "Import in a module: " : "Run in HTML and check the console: ", example);
  const text = javascript(filename, simulation);
  const pre = document.createElement("pre");
  const code = document.createElement("code");
  code.className = "hljs language-javascript";
  code.innerHTML = highlight("javascript", text);
  pre.append(code);
  panel.append(summary, copyButton("Copy JS", () => text), hint, pre);
  return panel;
}

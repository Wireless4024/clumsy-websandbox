import type { Diagnostic, WebSandbox } from "./sdk/websandbox.js";
import type { Editor } from "./editor.js";
import { usage } from "./download.js";
import { foldExamples } from "./folds.js";
import { type Example, examples, exampleLine, prepare, renderer } from "./examples.js";

function element<K extends keyof HTMLElementTagNameMap>(tag: K, className = "", textContent = "") {
  return Object.assign(document.createElement(tag), { className, textContent });
}

function button(text: string, onclick: () => void, style = "") {
  return Object.assign(element("button", style, text), { type: "button", onclick });
}

const payload = new URL("./payload/", import.meta.url);
const mb = (bytes: number) => `${Math.ceil(bytes / 1e6)} MB`;

function mount(config: { websandbox: string; size: number; source: string }) {
  const key = `websandbox:${payload.pathname}`;
  let compiler: WebSandbox | null = null;
  let active: Block | null = null, asking: Block | null = null;
  let pageApproval: boolean | undefined;

  // Another chapter can revoke consent while this page is open. Only rely
  // on a page-local decision when the browser won't store the preference.
  function approved() {
    if (pageApproval !== undefined) return pageApproval;
    try { return localStorage.getItem(key) === config.websandbox; } catch { return false; }
  }

  async function permission(allow: boolean) {
    try {
      if (allow) localStorage.setItem(key, config.websandbox);
      else localStorage.removeItem(key);
      pageApproval = undefined;
    } catch {
      pageApproval = allow;
    }
    refresh();
    if (!allow) {
      compiler?.close();
      compiler = null;
      try { await caches.delete(key); } catch { /* storage disabled */ }
    }
  }

  function refresh() {
    const agreed = approved();
    for (const block of blocks) {
      const running = active === block;
      block.runButton.textContent = running ? "Stop" : "Run";
      block.runButton.classList.toggle("snippet-stop", running);
      block.runButton.disabled = !!active && !running;
      block.editButton.disabled = block.resetButton.disabled = running;
      if (block.editor) block.editor.readOnly = running;
      block.forgetButton.hidden = !agreed || !!active;
    }
  }

  class Block {
    readonly pre;
    readonly box;
    readonly bar = element("div", "snippet-bar");
    readonly runButton;
    readonly editButton;
    readonly resetButton;
    readonly forgetButton;
    readonly status;
    readonly output;
    controller?: AbortController;
    removeDownload?: () => void;
    view?: HTMLElement;
    editor: Editor | null = null;
    errors: number[] = [];

    constructor(readonly example: Example) {
      this.pre = example.code.parentElement!;
      this.box = element("div", "snippet");
      this.pre.replaceWith(this.box);
      this.runButton = button("Run", () => {
        if (active === this) {
          this.controller?.abort();
          compiler?.stop();
        } else this.run();
      }, "snippet-run");
      this.editButton = button("Edit", () => this.edit());
      this.resetButton = button("Reset", () => {
        this.editor?.element.remove();
        this.editor = null;
        this.pre.hidden = this.editButton.hidden = false;
        this.resetButton.hidden = true;
        this.clear();
      });
      this.resetButton.hidden = true;
      this.forgetButton = button("Forget permission", () => permission(false), "snippet-forget");
      this.status = element("span", "snippet-status");
      this.status.setAttribute("role", "status");
      const licenses = element("a", "snippet-licenses", "Third-party licenses");
      licenses.href = new URL("./licenses/", import.meta.url).href;
      licenses.target = "_blank";
      licenses.rel = "noopener";
      this.bar.append(this.runButton, this.editButton, this.resetButton, this.status, this.forgetButton, licenses);
      this.output = element("div", "snippet-output");
      this.output.hidden = true;
      this.box.append(this.pre, this.bar, this.output);
    }

    clear() {
      if (asking === this) asking = null;
      this.removeDownload?.();
      this.removeDownload = undefined;
      this.output.replaceChildren();
      this.output.hidden = true;
      this.view?.remove();
      this.errors = [];
      this.say("");
    }

    offerDownload(file: Blob) {
      const link = element("a");
      link.href = URL.createObjectURL(file);
      link.download = "example.wasm";
      let panel: HTMLDetailsElement | undefined;
      const download = button("Download WASM", () => {
        link.click();
        if (!panel) {
          panel = usage(link.download, this.example.mode);
          this.bar.after(panel);
        }
        panel.open = true;
      });
      this.status.before(download);
      this.removeDownload = () => {
        URL.revokeObjectURL(link.href);
        download.remove();
        panel?.remove();
      };
    }

    say(text: string, style = "") {
      this.status.textContent = text;
      this.status.className = `snippet-status ${style}`;
    }

    show(node: Node) {
      this.output.hidden = false;
      this.output.append(node);
    }

    async edit(line?: number) {
      if (!this.editor) {
        const { Editor } = await import("./editor.js");
        if (this.editor) return;
        const parts = folds.get(this.example.code) ?? [{ text: this.example.source }];
        this.editor = new Editor(this.pre, parts, () => this.run());
        this.editor.element.addEventListener("input", () => this.clear());
        this.editor.mark(this.errors);
        this.pre.hidden = this.editButton.hidden = true;
        this.resetButton.hidden = false;
        refresh(); // A warning can open the editor read-only during a simulation.
      }
      if (line) this.editor.reveal(line);
      else this.editor.focus();
    }

    diagnose(diagnostics: Diagnostic[], program: ReturnType<typeof prepare>) {
      if (!diagnostics.length) return;
      for (const { level, rendered, spans } of diagnostics) {
        const error = level === "error";
        const diagnostic = element("pre", "snippet-diagnostic", rendered.trimEnd());
        if (error) diagnostic.classList.add("snippet-error");
        const line = exampleLine(spans, config.source, program);
        if (line) {
          if (error) this.errors.push(line);
          this.show(button(`Go to line ${line}`, () => this.edit(line)));
        }
        this.show(diagnostic);
      }
      this.editor?.mark(this.errors);
    }

    ask() {
      this.say("");
      asking = this;
      const prompt = element("div", "snippet-ask");
      prompt.append(element("strong", "", "Run Rust in this tab?"),
        element("p", "", `The compiler and libraries are a ${mb(config.size)} download and need substantial memory. ` +
          "Code runs locally. This browser can cache files and remember your approval for this book and payload."),
        button("Download and run", () => { permission(true); this.run(); }, "snippet-run"),
        button("Not now", () => this.clear()));
      this.show(prompt);
    }

    async run() {
      if (active) return;
      asking?.clear();
      this.clear();
      this.editor?.mark([]);
      if (!approved()) return this.ask();
      active = this;
      this.controller = new AbortController();
      const { signal } = this.controller;
      // Module imports and book hooks may not settle when the run is stopped.
      const stopped = new Promise<void>(resolve => signal.addEventListener("abort", () => resolve(), { once: true }));
      refresh();
      try {
        if (!compiler) {
          this.say("Loading compiler…");
          const sdk = await Promise.race([stopped, import("./sdk/websandbox.js")]);
          if (!sdk || signal.aborted) return;
          if (!approved()) return this.ask();
          compiler = await sdk.WebSandbox.load(payload, {
            signal, cacheName: key, expectedId: config.websandbox,
            onProgress: ({ loaded, total }) => this.say(`Loading ${mb(loaded)} / ${mb(total)}`),
          });
        }
        this.say("Compiling and running…");
        await this.execute(compiler, signal, stopped);
      } catch (error) {
        if (!signal.aborted) {
          const message = error instanceof Error ? error.message : String(error);
          this.show(element("pre", "snippet-diagnostic snippet-error", message));
          this.say("Could not run", "snippet-error");
          if (!(error instanceof Error && "diagnostics" in error)) {
            compiler?.close();
            compiler = null;
          }
        }
      } finally {
        if (signal.aborted) this.say("Stopped");
        this.controller.abort();
        active = null;
        refresh();
      }
    }

    async execute(compiler: WebSandbox, signal: AbortSignal, stopped: Promise<void>) {
      const { code, mode } = this.example;
      const program = prepare({ code, mode, source: this.editor?.value ?? this.example.source });
      // Each run gets a fresh view. A stopped renderer cannot paint over a new one.
      const view = this.view = element("div", "snippet-view");
      this.output.before(view);
      const context = { view, code, signal };
      const printed = document.createTextNode("");
      const onOutput = (text: string) => {
        if (!printed.parentNode) {
          const pre = element("pre", "snippet-printed");
          pre.append(printed);
          this.show(pre);
        }
        const room = 200_000 - printed.length;
        if (room >= 0) printed.appendData(text.length > room ? text.slice(0, room) + "\n[output truncated]" : text);
        return window.websandbox?.onOutput?.({ ...context, text });
      };
      const options = { onOutput, onWasm: (file: Blob) => this.offerDownload(file) };
      if (mode === "simulation") {
        const render = renderer(code);
        // Show compilation diagnostics at initialization only. Step failures
        // carry the same diagnostics alongside the runtime error.
        const sim = await compiler.simulation(program.source, options).catch(error => {
          this.diagnose(error.diagnostics ?? [], program);
          throw error;
        });
        try {
          this.diagnose(sim.diagnostics, program);
          this.say("Running");
          await Promise.race([stopped, render({ ...context, step: sim.step })]);
        } finally {
          sim.close();
        }
      } else {
        const result = await compiler.run(program.source, options);
        this.diagnose(result.diagnostics, program);
        if (result.code === null) return this.say("Did not compile", "snippet-error");
        if (result.panicked) return this.say("Panicked", "snippet-error");
        if (result.code !== 0) return this.say(result.trap || `Exit code ${result.code}`, "snippet-error");
      }
      this.say("Finished", "snippet-ok");
    }
  }

  const blocks = examples(document).map(example => new Block(example));
  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) refresh();
  });
  refresh();
}

// Reading and expanding examples needs neither a compiler nor isolation.
const folds = foldExamples(document);
const script = document.querySelector<HTMLScriptElement>("script[data-websandbox]");
if (script && globalThis.crossOriginIsolated && typeof SharedArrayBuffer !== "undefined" &&
    typeof Worker !== "undefined" && typeof Atomics.waitAsync === "function") {
  const { websandbox, size, source } = script.dataset;
  if (websandbox && size && source) mount({ websandbox, size: Number(size), source });
}

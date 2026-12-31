// mdBook has already removed the `# ` prefixes. textContent includes its
// hidden lines, so the editor, tests and rustc all use the same source.
export function examples(doc) {
  return [...doc.querySelectorAll("main pre > code.language-rust.runnable")].map(code => ({
    code, source: code.textContent,
    mode: code.classList.contains("simulation") ? "simulation" : "run",
  }));
}

function element(tag, className = "", textContent = "") {
  return Object.assign(document.createElement(tag), { className, textContent });
}

function button(text, onclick, style) {
  return Object.assign(element("button", style, text), { type: "button", onclick });
}

// rustc also reports the SDK's entry macro in this file. Only authored lines
// can be selected in the editor or satisfy a compile_fail expectation.
export function exampleLine(spans, file, lines) {
  return spans?.find(s => s.is_primary && s.file_name === file && s.line_start <= lines)?.line_start;
}

const payload = new URL("./payload/", import.meta.url);
const mb = bytes => `${Math.ceil(bytes / 1e6)} MB`;

function mount(config) {
  const key = `websandbox:${payload.pathname}`;
  let compiler, active, asking;
  let pageApproval;

  // Another chapter can revoke consent while this page is open. Only rely
  // on a page-local decision when the browser won't store the preference.
  function approved() {
    if (pageApproval !== undefined) return pageApproval;
    try { return localStorage.getItem(key) === config.websandbox; } catch { return false; }
  }

  async function permission(allow) {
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
      if (block.editor) block.editor.input.readOnly = running;
      block.forgetButton.hidden = !agreed || !!active;
    }
  }

  class Block {
    constructor({ code, source, mode }) {
      this.code = code;
      this.source = source;
      this.mode = mode;
      this.pre = code.parentElement;
      this.box = element("div", "snippet");
      this.pre.replaceWith(this.box);
      this.runButton = button("Run", () => {
        if (active === this) {
          this.controller.abort();
          compiler?.stop();
        } else this.run();
      }, "snippet-run");
      this.editButton = button("Edit", () => this.edit());
      this.resetButton = button("Reset", () => {
        this.editor.element.remove();
        this.editor = null;
        this.pre.hidden = this.editButton.hidden = false;
        this.resetButton.hidden = true;
        this.clear();
      });
      this.resetButton.hidden = true;
      this.forgetButton = button("Forget permission", () => permission(false), "snippet-forget");
      this.status = element("span", "snippet-status");
      this.status.setAttribute("role", "status");
      const bar = element("div", "snippet-bar");
      const licenses = element("a", "snippet-licenses", "Third-party licenses");
      licenses.href = new URL("./licenses/", import.meta.url);
      licenses.target = "_blank";
      licenses.rel = "noopener";
      bar.append(this.runButton, this.editButton, this.resetButton, this.status, this.forgetButton, licenses);
      this.output = element("div", "snippet-output");
      this.output.hidden = true;
      this.box.append(this.pre, bar, this.output);
    }

    clear() {
      if (asking === this) asking = null;
      this.output.replaceChildren();
      this.output.hidden = true;
      this.view?.remove();
      this.errors = [];
      this.say("");
    }

    say(text, style = "") {
      this.status.textContent = text;
      this.status.className = `snippet-status ${style}`;
    }

    show(node) {
      this.output.hidden = false;
      this.output.append(node);
    }

    async edit(line) {
      if (!this.editor) {
        const { Editor } = await import("./editor.js");
        if (this.editor) return;
        this.editor = new Editor(this.pre, { text: this.source, onRun: () => this.run() });
        this.editor.input.addEventListener("input", () => this.clear());
        this.editor.mark(this.errors ?? []);
        this.pre.hidden = this.editButton.hidden = true;
        this.resetButton.hidden = false;
        refresh(); // A warning can open the editor read-only during a simulation.
      }
      if (line) this.editor.reveal(line);
      else this.editor.focus();
    }

    diagnose(diagnostics) {
      if (!diagnostics.length) return;
      const lines = (this.editor?.value ?? this.source).split("\n").length;
      for (const { level, rendered, spans } of diagnostics) {
        const error = level === "error";
        const diagnostic = element("pre", "snippet-diagnostic", rendered.trimEnd());
        if (error) diagnostic.classList.add("snippet-error");
        const line = exampleLine(spans, config.source, lines);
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
      const stopped = new Promise(resolve => signal.addEventListener("abort", () => resolve(), { once: true }));
      refresh();
      try {
        if (!compiler) {
          this.say("Loading compiler…");
          const sdk = await Promise.race([stopped, import("./sdk/websandbox.js")]);
          if (signal.aborted) return;
          if (!approved()) return this.ask();
          compiler = await sdk.WebSandbox.load(payload, {
            signal, cacheName: key, expectedId: config.websandbox,
            onProgress: ({ loaded, total }) => this.say(`Loading ${mb(loaded)} / ${mb(total)}`),
          });
        }
        this.say("Compiling and running…");
        await this.execute(this.editor?.value ?? this.source, signal, stopped);
      } catch (error) {
        if (!signal.aborted) {
          this.show(element("pre", "snippet-diagnostic snippet-error", String(error.message ?? error)));
          this.say("Could not run", "snippet-error");
          if (!error.diagnostics) {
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

    async execute(source, signal, stopped) {
      // Each run gets a fresh view. A stopped renderer cannot paint over a new one.
      const view = this.view = element("div", "snippet-view");
      this.output.before(view);
      const context = { view, code: this.code, signal };
      const printed = document.createTextNode("");
      const onOutput = text => {
        if (!printed.parentNode) {
          const pre = element("pre", "snippet-printed");
          pre.append(printed);
          this.show(pre);
        }
        const room = 200_000 - printed.length;
        if (room >= 0) printed.appendData(text.length > room ? text.slice(0, room) + "\n[output truncated]" : text);
        return window.websandbox?.onOutput?.({ ...context, text });
      };
      if (this.mode === "simulation") {
        const render = window.websandbox?.simulation;
        if (!render) throw new Error("This example needs a book simulation renderer");
        // Show compilation diagnostics at initialization only. Step failures
        // carry the same diagnostics alongside the runtime error.
        const sim = await compiler.simulation(source, { onOutput }).catch(error => {
          this.diagnose(error.diagnostics ?? []);
          throw error;
        });
        try {
          this.diagnose(sim.diagnostics);
          this.say("Running");
          await Promise.race([stopped, render({ ...context, step: sim.step })]);
        } finally {
          sim.close();
        }
      } else {
        const result = await compiler.run(source, { onOutput });
        this.diagnose(result.diagnostics);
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

const script = document.querySelector("script[data-websandbox]");
if (script && globalThis.crossOriginIsolated && typeof SharedArrayBuffer !== "undefined" &&
    typeof Worker !== "undefined" && typeof Atomics.waitAsync === "function") {
  mount(script.dataset);
}

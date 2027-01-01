// Paint syntax colours behind a native textarea. The browser still handles
// undo, selection, input methods and accessibility.
import { copyButton, highlight } from "./code.js";
import { type Part, foldTitle } from "./folds.js";

const INDENT = "    ";

function element<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, properties = {}) {
  return Object.assign(document.createElement(tag), { className }, properties);
}

export class Editor {
  readonly element = element("div", "snippet-edits hljs");
  private readonly parts: (string | Field)[];

  constructor(pre: HTMLElement, parts: Part[], onRun: () => void) {
    pre.after(this.element);
    this.element.style.fontSize = getComputedStyle(pre.querySelector("code") ?? pre).fontSize;
    // Measure once outside any closed disclosure: its contents have no layout.
    const probe = element("div", "snippet-paint", { textContent: "x\n".repeat(10) });
    probe.style.cssText = "position: absolute; visibility: hidden; padding: 0; line-height: normal";
    this.element.append(probe);
    this.element.style.setProperty("--line", `${probe.getBoundingClientRect().height / 10}px`);
    probe.remove();

    // Native undo, IME and selection stay local to each editable section.
    // Closing one never rewrites its textarea or the source around it.
    this.parts = parts.map(part => {
      if (typeof part === "string") return part;
      const field = new Field(part, onRun);
      this.element.append(field.fold ?? field.element);
      return field;
    });
    this.element.addEventListener("input", () => this.mark([]));
    if (parts.length > 1 && pre.querySelector(".clip-button")) {
      const copy = copyButton("Copy all", () => this.value);
      copy.className = "snippet-copy";
      this.element.addEventListener("input", () => { copy.textContent = "Copy all"; });
      this.element.append(copy);
    }
  }

  get value() {
    return this.parts.map(part => typeof part === "string" ? part : part.value).join("\n");
  }

  set readOnly(running: boolean) {
    for (const part of this.parts) if (typeof part !== "string") part.input.readOnly = running;
  }

  focus() {
    for (const part of this.parts) {
      if (typeof part !== "string" && (!part.fold || part.fold.open)) return part.focus();
    }
    this.element.querySelector("summary")?.focus();
  }

  mark(lines: number[]) {
    const errors = new Set(lines);
    let first = 1;
    for (const part of this.parts) {
      if (typeof part === "string") first++; // directive line
      else {
        part.mark(first, errors);
        first += part.lines;
      }
    }
  }

  reveal(line: number) {
    for (const part of this.parts) {
      if (typeof part !== "string" && part.first <= line && line < part.first + part.lines) {
        if (part.fold) part.fold.open = true;
        part.reveal(line - part.first + 1);
        return;
      }
    }
  }
}

class Field {
  readonly element;
  readonly input;
  readonly fold?: HTMLDetailsElement;
  first = 0;
  lines = 0;
  private readonly onRun;
  private readonly gutter;
  private readonly marks;
  private readonly paint;
  private escaped = false;

  constructor({ text, label = "", fold }: Exclude<Part, string>, onRun: () => void) {
    this.onRun = onRun;
    this.gutter = element("div", "snippet-gutter");
    this.marks = element("div", "snippet-marks");
    this.paint = element("div", "snippet-paint");
    this.input = element("textarea", "snippet-input", { spellcheck: false, wrap: "off", value: text });
    for (const off of ["autocapitalize", "autocomplete", "autocorrect"]) this.input.setAttribute(off, "off");
    this.gutter.setAttribute("aria-hidden", "true");
    this.paint.setAttribute("aria-hidden", "true");
    const stack = element("div", "snippet-stack");
    stack.append(this.marks, this.paint, this.input);
    this.element = element("div", "snippet-editor hljs");
    this.element.append(this.gutter, stack);
    if (fold) {
      this.fold = element("details", "", { open: fold.open });
      this.fold.append(element("summary", ""), this.element);
    }
    const paint = () => {
      // A trailing newline adds a line to a textarea but not a preformatted div.
      this.paint.innerHTML = highlight("rust", this.value) + "\n";
      const lines = this.value.split("\n").length;
      if (this.lines !== lines) {
        this.lines = lines;
        this.element.style.setProperty("--lines", String(lines));
        if (this.fold) this.fold.firstElementChild!.textContent = foldTitle(label, lines);
      }
    };
    this.input.addEventListener("input", paint);
    this.input.addEventListener("keydown", (event) => this.key(event));
    // The layers are as large as the text, so the textarea itself never has to scroll: when the
    // browser scrolls it anyway to show the caret, the paint would no longer be under the text.
    this.input.addEventListener("scroll", () => this.input.scrollTo(0, 0));
    paint();
  }

  get value() {
    return this.input.value;
  }

  focus() {
    this.input.focus({ preventScroll: true });
  }

  /** Puts the caret at the start of `line` (from 1) and brings it into view. */
  reveal(line: number) {
    let at = 0;
    for (let n = 1; n < line && at >= 0; n++) at = this.value.indexOf("\n", at) + 1 || -1;
    if (at < 0) return;
    this.focus();
    this.input.setSelectionRange(at, at);
    this.gutter.children[line - 1]?.scrollIntoView({ block: "nearest" });
  }

  mark(first: number, errors: Set<number>) {
    if (first !== this.first || this.lines !== this.gutter.childElementCount) {
      this.first = first;
      this.gutter.replaceChildren(...Array.from({ length: this.lines }, (_, i) => element("div", "", { textContent: first + i })));
      this.input.setAttribute("aria-label", `Rust source from line ${first}. Escape, then Tab, leaves the editor.`);
    }
    if (!errors.size && !this.marks.hasChildNodes()) return;
    this.marks.replaceChildren();
    for (const [i, number] of [...this.gutter.children].entries()) {
      const marked = errors.has(first + i);
      number.classList.toggle("snippet-bad", marked);
      if (marked) this.marks.append(element("div", "", { style: `top: calc(var(--pad) + ${i} * var(--line))` }));
    }
  }

  /** Replaces `[start, end)` as typing would (one undo step), then selects `[from, to)`. */
  private replace(start: number, end: number, text: string, from: number, to = from) {
    const input = this.input;
    input.setSelectionRange(start, end);
    // execCommand is the one way to change a text field and keep its undo history.
    const typed = text ? document.execCommand("insertText", false, text) : document.execCommand("delete");
    if (!typed) {
      input.setRangeText(text, start, end);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    input.setSelectionRange(from, to);
  }

  private key(event: KeyboardEvent) {
    const input = this.input;
    if (input.readOnly) return;
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      this.onRun();
      return;
    }
    if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.key === "Shift") return;
    const escaped = this.escaped;
    this.escaped = event.key === "Escape";
    const { selectionStart: start, selectionEnd: end, value } = input;
    const lineStart = value.lastIndexOf("\n", start - 1) + 1;
    const before = value.slice(lineStart, start);

    if (event.key === "Tab" && !escaped) {
      event.preventDefault();
      if (start === end && !event.shiftKey) {
        this.replace(start, end, INDENT, start + INDENT.length);
        return;
      }
      // Whole lines of the selection, in or out by one level.
      const block = value.slice(lineStart, end);
      const moved = event.shiftKey ? block.replace(/^( {1,4}|\t)/gm, "") : block.replace(/^(?=.)/gm, INDENT);
      if (moved === block) return;
      const first = moved.split("\n", 1)[0].length - block.split("\n", 1)[0].length;
      this.replace(lineStart, end, moved, Math.max(start + first, lineStart), lineStart + moved.length);
    } else if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      const indent = before.match(/^[ \t]*/)?.[0] ?? "";
      const next = indent + (/[{([]\s*$/.test(before) ? INDENT : "");
      this.replace(start, end, "\n" + next, start + 1 + next.length);
    } else if (event.key === "}" && start === end && /^[ \t]+$/.test(before)) {
      // A closing brace on a line of its own closes the level above.
      event.preventDefault();
      const from = Math.max(lineStart, start - INDENT.length);
      this.replace(from, end, "}", from + 1);
    }
  }
}

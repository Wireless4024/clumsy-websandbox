// Paint syntax colours behind a native textarea. The browser still handles
// undo, selection, input methods and accessibility.

const INDENT = "    ";

/** @returns {any} */
const element = (tag, className, properties = {}) =>
  Object.assign(document.createElement(tag), { className }, properties);

/** Rust as Highlight.js markup; as plain text if the page has no Highlight.js. */
function highlight(text) {
  try {
    return globalThis.hljs.highlight("rust", text, true).value;
  } catch {
    return text.replace(/[&<>]/g, (c) => `&#${c.charCodeAt(0)};`);
  }
}

export class Editor {
  /**
   * Puts the editor after `pre`, the code block it stands in for, in that block's font.
   * @param {HTMLElement} pre
   * @param {object} options
   * @param {string} options.text
   * @param {() => void} options.onRun Ctrl+Enter or Cmd+Enter
   */
  constructor(pre, { text, onRun }) {
    this.onRun = onRun;
    this.gutter = element("div", "snippet-gutter");
    this.marks = element("div", "snippet-marks");
    this.paint = element("div", "snippet-paint");
    /** @type {HTMLTextAreaElement} */
    this.input = element("textarea", "snippet-input", { spellcheck: false, wrap: "off", value: text });
    for (const off of ["autocapitalize", "autocomplete", "autocorrect"]) this.input.setAttribute(off, "off");
    this.input.setAttribute("aria-label", "Rust source of this example. Escape, then Tab, leaves the editor.");
    this.gutter.setAttribute("aria-hidden", "true");
    this.paint.setAttribute("aria-hidden", "true");
    const stack = element("div", "snippet-stack");
    stack.append(this.marks, this.paint, this.input);
    this.element = element("div", "snippet-editor hljs");
    this.element.append(this.gutter, stack);
    pre.after(this.element);

    // The block's own size and line pitch, so that entering the editor moves no line. The pitch
    // is measured (the block's `line-height` is `normal`) and then fixed for every layer.
    this.element.style.fontSize = getComputedStyle(pre.querySelector("code") ?? pre).fontSize;
    const probe = element("div", "snippet-paint", { textContent: "x\n".repeat(10) });
    probe.style.cssText = "position: absolute; visibility: hidden; padding: 0; line-height: normal";
    stack.append(probe);
    this.element.style.setProperty("--line", `${probe.getBoundingClientRect().height / 10}px`);
    probe.remove();

    /** Lines the compiler complained about. @type {Set<number>} */
    this.marked = new Set();
    this.lines = 0;
    /** After Escape the next Tab moves the focus on, as it does everywhere else. */
    this.escaped = false;
    this.input.addEventListener("input", () => {
      this.marked.clear();
      this.render();
    });
    this.input.addEventListener("keydown", (event) => this.key(event));
    // The layers are as large as the text, so the textarea itself never has to scroll: when the
    // browser scrolls it anyway to show the caret, the paint would no longer be under the text.
    this.input.addEventListener("scroll", () => this.input.scrollTo(0, 0));
    this.render();
  }

  get value() {
    return this.input.value;
  }

  focus() {
    this.input.focus({ preventScroll: true });
  }

  /** Marks the lines of compiler errors; any edit clears them. @param {Iterable<number>} lines */
  mark(lines) {
    this.marked = new Set(lines);
    this.render();
  }

  /** Puts the caret at the start of `line` (from 1) and brings it into view. */
  reveal(line) {
    let at = 0;
    for (let n = 1; n < line && at >= 0; n++) at = this.value.indexOf("\n", at) + 1 || -1;
    if (at < 0) return;
    this.focus();
    this.input.setSelectionRange(at, at);
    this.gutter.children[line - 1]?.scrollIntoView({ block: "nearest" });
  }

  render() {
    const text = this.value;
    // A line break at the very end shows no line of its own in the paint, but does in the
    // textarea: one more break makes them agree.
    this.paint.innerHTML = highlight(text) + "\n";
    const lines = text.split("\n").length;
    if (lines !== this.lines) {
      this.lines = lines;
      this.element.style.setProperty("--lines", String(lines));
      this.gutter.replaceChildren(...Array.from({ length: lines }, (_, i) => element("div", "", { textContent: i + 1 })));
    }
    this.marks.replaceChildren();
    for (const [i, number] of [...this.gutter.children].entries()) {
      const marked = this.marked.has(i + 1);
      number.classList.toggle("snippet-bad", marked);
      if (marked) this.marks.append(element("div", "", { style: `top: calc(var(--pad) + ${i} * var(--line))` }));
    }
  }

  /** Replaces `[start, end)` as typing would (one undo step), then selects `[from, to)`. */
  replace(start, end, text, from, to = from) {
    const input = this.input;
    input.setSelectionRange(start, end);
    // execCommand is the one way to change a text field and keep its undo history.
    const typed = text ? document.execCommand("insertText", false, text) : document.execCommand("delete");
    if (!typed) {
      input.setRangeText(text, start, end);
      input.dispatchEvent(new Event("input"));
    }
    input.setSelectionRange(from, to);
  }

  /** @param {KeyboardEvent} event */
  key(event) {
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
      const indent = /^[ \t]*/.exec(before)[0] + (/[{([]\s*$/.test(before) ? INDENT : "");
      this.replace(start, end, "\n" + indent, start + 1 + indent.length);
    } else if (event.key === "}" && start === end && /^[ \t]+$/.test(before)) {
      // A closing brace on a line of its own closes the level above.
      event.preventDefault();
      const from = Math.max(lineStart, start - INDENT.length);
      this.replace(from, end, "}", from + 1);
    }
  }
}

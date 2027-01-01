import { rustTokens } from "./examples.js";

// A string is a whole directive line, kept verbatim between editable sections.
// Joining the parts with LF always restores the complete authored source.
export type Part = string | { text: string; label?: string; fold?: HTMLDetailsElement };

function split(source: string) {
  const parts: Part[] = [];
  let start = 0, label: string | undefined;
  for (const token of rustTokens(source)) {
    const marker = /^\/\/\s+(UNFOLD|FOLD(?:\s*:\s*(.*))?)\s*$/.exec(token[0]);
    if (!marker) continue;
    const line = source.lastIndexOf("\n", token.index - 1) + 1;
    if (source.slice(line, token.index).trim()) continue;
    const unfold = marker[1] === "UNFOLD";
    if (!start && unfold) label = "";
    if (start < line) parts.push({ text: source.slice(start, line - 1), label });
    const end = token.index + token[0].length;
    parts.push(source.slice(line, end));
    start = end + 1;
    label = unfold ? undefined : marker[2]?.trim() ?? "";
  }
  if (start <= source.length) parts.push({ text: source.slice(start), label });
  return parts;
}

export function foldTitle(label: string, lines: number) {
  const count = `${lines} ${lines === 1 ? "line" : "lines"}`;
  return label ? `${label} (${count})` : count;
}

// Take the next characters from a working copy, retaining Highlight.js spans
// and mdBook's own hidden lines even when they cross a section boundary.
function take(code: Node, length: number) {
  const nodes = document.createTreeWalker(code, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  range.setStart(code, 0);
  for (let node; (node = nodes.nextNode());) {
    const size = node.textContent!.length;
    if (length <= size) {
      range.setEnd(node, length);
      return range.extractContents();
    }
    length -= size;
  }
  return document.createDocumentFragment();
}

export function foldExamples(doc: Document) {
  const folded = new Map<HTMLElement, Part[]>();
  for (const code of doc.querySelectorAll<HTMLElement>("main pre > code.language-rust")) {
    const source = code.textContent;
    if (!source?.includes("FOLD")) continue;
    const parts = split(source);
    if (!parts.some(part => typeof part !== "string" && part.label !== undefined)) continue;

    // Keep the original code as the first, non-rendered child. mdBook's Copy
    // reads its complete innerText, not the visible labels or a partial program.
    const copy = code.cloneNode(true);
    const view = document.createElement("code");
    view.className = "hljs snippet-folds";
    for (const [i, part] of parts.entries()) {
      if (i) take(copy, 1); // separating newline
      if (typeof part === "string") {
        take(copy, part.length);
        continue;
      }
      const body = document.createElement("span");
      body.append(take(copy, part.text.length));
      if (part.label === undefined) view.append(body);
      else {
        const fold = part.fold = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = foldTitle(part.label, part.text.split("\n").length);
        fold.append(summary, body);
        view.append(fold);
      }
    }
    code.hidden = true;
    code.after(view);
    folded.set(code, parts);
  }
  return folded;
}

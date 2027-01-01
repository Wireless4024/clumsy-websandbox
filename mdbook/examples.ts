import type { Diagnostic, ProgramMode } from "./sdk/websandbox.js";

export interface Example {
  code: HTMLElement;
  source: string;
  mode: ProgramMode;
}

// mdBook strips the `# ` prefixes. textContent retains the hidden Rust lines.
export function examples(doc: Document): Example[] {
  return [...doc.querySelectorAll<HTMLElement>("main pre > code.language-rust.runnable")].map(code => ({
    code, source: code.textContent ?? "",
    mode: code.classList.contains("simulation") ? "simulation" : "run",
  }));
}

// Both the main detector and folding directives need real Rust tokens: text
// inside a literal or a nested block comment is neither code nor a line comment.
export function* rustTokens(source: string) {
  const tokens = /\/\/[^\n]*|\/\*|[bc]?r(#*)"[\s\S]*?"\1|"(?:\\[\s\S]|[^"\\])*"|'(?:\\.|[^\\'\n])'|(?:r#)?[_\p{ID_Start}]\p{ID_Continue}*|\S/gu;
  for (let match; (match = tokens.exec(source));) {
    if (match[0] === "/*") {
      // Block comments nest, and quotes inside them have no special meaning.
      const delimiters = /\/\*|\*\//g;
      delimiters.lastIndex = tokens.lastIndex;
      for (let nested = 1; nested;) {
        const delimiter = delimiters.exec(source);
        if (!delimiter) return;
        nested += delimiter[0] === "/*" ? 1 : -1;
      }
      tokens.lastIndex = delimiters.lastIndex;
    } else yield match;
  }
}

// Look for an explicit crate-level entry point, not a nested helper.
// Only rustc can expand macros and cfgs.
function hasMain(source: string) {
  let depth = 0, afterFn = false;
  for (const [token] of rustTokens(source)) {
    if (token.startsWith("//")) continue;
    if (afterFn && (token === "main" || token === "r#main")) return true;
    afterFn = depth === 0 && token === "fn";
    if ("({[".includes(token)) depth++;
    if (")}]".includes(token)) depth--;
  }
  return false;
}

/** Both the reader and the built-book checker compile exactly this source. */
export function prepare({ code, source, mode }: Example) {
  const hooks = window.websandbox;
  const wrapper = mode === "run" && hooks?.prepare && !hasMain(source)
    ? hooks.prepare({ code, source }) : undefined;
  const lines = source.split("\n").length;
  if (!wrapper) return { source, lines, offset: 0 };
  const { prefix, suffix } = wrapper;
  return { source: `${prefix}\n${source}\n${suffix}`, lines, offset: prefix.split("\n").length };
}

// Neither a book wrapper nor the SDK's appended entry macro is an authored
// line. Don't link to one or count an error there as a compile_fail success.
export function exampleLine(spans: Diagnostic["spans"], file: string, { lines, offset }: ReturnType<typeof prepare>) {
  const span = spans?.find(s => s.is_primary && s.file_name === file &&
    s.line_start > offset && s.line_start <= offset + lines);
  return span && span.line_start - offset;
}

export function renderer(code: HTMLElement) {
  const hooks = window.websandbox;
  const matches = Object.keys(hooks?.renderers ?? {}).filter(name => code.classList.contains(name));
  if (matches.length > 1) throw new Error(`Multiple simulation renderers: ${matches.join(", ")}`);
  const render = matches.length ? hooks?.renderers?.[matches[0]] : hooks?.simulation;
  if (!render) throw new Error("This example needs a book simulation renderer");
  return render;
}

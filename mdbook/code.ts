declare const hljs: { highlight(language: string, text: string, ignoreIllegal: boolean): { value: string } };

/** Use mdBook's syntax colours when available, otherwise escape as plain text. */
export function highlight(language: string, text: string) {
  try {
    return hljs.highlight(language, text, true).value;
  } catch {
    return text.replace(/[&<>]/g, c => `&#${c.charCodeAt(0)};`);
  }
}

export function copyButton(label: string, text: () => string) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(text());
      button.textContent = "Copied!";
    } catch { button.textContent = "Copy failed"; }
  };
  button.onblur = () => { button.textContent = label; };
  return button;
}

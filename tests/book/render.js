// A book can use its own controls and frame format without modifying Rust's SDK.
/** @type {NonNullable<Window["websandbox"]>} */
const counterBook = window.websandbox ??= {};
counterBook.onOutput = ({ view, text }) => {
  if (/^\d+\n$/.test(text)) view.textContent = `Last number: ${text.trim()}`;
};

counterBook.simulation = async ({ view, signal, step }) => {
  const button = document.createElement("button");
  button.textContent = "Add 2";
  const total = document.createElement("output");
  view.append(button, total);
  signal.addEventListener("abort", () => { button.disabled = true; }, { once: true });
  let increment = 0;
  while (!signal.aborted) {
    button.disabled = true;
    const [value] = await step([increment]);
    total.value = String(value);
    button.disabled = false;
    await new Promise(resolve => button.addEventListener("click", resolve, { once: true, signal }));
    increment = 2;
  }
};

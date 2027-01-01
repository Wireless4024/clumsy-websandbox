/** @type {NonNullable<Window["websandbox"]>["renderers"]} */
const simulations = (window.websandbox ??= {}).renderers ??= {};
simulations.gravity = async ({ view, signal, step }) => {
  const kick = document.createElement("button");
  kick.setAttribute("aria-label", "Kick the ball");
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Canvas 2D unavailable");
  kick.append(canvas);
  const score = document.createElement("output");
  view.append(kick, score);

  // Events may arrive while Wasm is busy. Only the frame loop calls step.
  let kicks = 0;
  function action() { kicks++; }
  kick.addEventListener("click", action, { signal });
  signal.addEventListener("abort", () => { kick.disabled = true; }, { once: true });
  while (!signal.aborted) {
    const input = kicks;
    kicks = 0;
    const [height, count] = await step([input]);
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = "#007acc";
    context.beginPath();
    context.arc(canvas.width / 2, canvas.height - 12 - height, 10, 0, Math.PI * 2);
    context.fill();
    score.value = `Kicks: ${count}`;
    await new Promise(requestAnimationFrame);
  }
};

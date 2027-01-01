// Called by serve.py --book SITE --test. Use one real browser compiler for
// the rendered chapters, including mdBook's includes and hidden lines.
const { readdirSync } = require("node:fs");
const { chromium } = require("playwright");

async function checkBook(paths) {
  const { examples, prepare, exampleLine } = await import("./websandbox/examples.js");
  if (examples(document).length) {
    const link = document.querySelector(".snippet-bar a.snippet-licenses");
    const index = link && await fetch(link.href);
    if (link?.textContent !== "Third-party licenses" || !index.ok) {
      throw new Error("Missing WebSandbox license link or index");
    }
    const doc = new DOMParser().parseFromString(await index.text(), "text/html");
    for (const anchor of doc.querySelectorAll("a[href]")) {
      const url = new URL(anchor.getAttribute("href"), index.url);
      if (!(await fetch(url)).ok) throw new Error(`Missing license document: ${url}`);
    }
  }
  const { WebSandbox } = await import("./websandbox/sdk/websandbox.js");
  const sandbox = await WebSandbox.load("./websandbox/payload/");
  let total = 0, failed = 0;
  try {
    for (const path of paths) {
      const response = await fetch(path);
      if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      for (const [i, example] of examples(doc).entries()) {
        const { code, mode } = example;
        const label = `${path} block ${i + 1}`;
        const checks = ["compile_fail", "no_run", "should_panic"].filter(flag => code.classList.contains(flag));
        const [expect] = checks;
        const timer = setTimeout(() => sandbox.stop(), 60_000);
        total++;
        try {
          const program = prepare(example);
          const { source } = program;
          if (checks.length > 1 || (mode === "simulation" && expect === "should_panic")) {
            throw new Error(`incompatible flags: ${code.className}`);
          }
          if (expect === "compile_fail" || expect === "no_run") {
            const result = await sandbox.compile(source, { mode });
            if (expect === "compile_fail") {
              const file = doc.querySelector("script[data-websandbox]").dataset.source;
              const rejected = result.diagnostics.some(d => d.level === "error" && exampleLine(d.spans, file, program));
              if (result.wasm || !rejected) throw new Error("expected a compiler error in the example");
            } else if (!result.wasm) throw result;
          } else if (mode === "simulation") {
            // Inputs and the meaning of frames belong to the book, not the runner.
            (await sandbox.simulation(source)).close();
          } else {
            const result = await sandbox.run(source);
            if (expect === "should_panic" ? !result.panicked : result.code !== 0) throw result;
          }
          console.log(`ok ${label}`);
        } catch (error) {
          failed++;
          const details = error.diagnostics?.map(d => d.rendered).join("") ?? "";
          console.error(`FAIL ${label}: ${error.message ?? error.trap ?? `exit ${error.code}`}\n` +
            details + (error.stdout ?? ""));
        } finally {
          clearTimeout(timer);
        }
      }
    }
  } finally {
    sandbox.close();
  }
  if (!total) throw new Error("No rust,runnable examples found");
  console.log(`${total - failed} of ${total} runnable blocks passed`);
  return failed === 0;
}

async function main(site, url) {
  const paths = readdirSync(site, { recursive: true })
    .filter(path => path.endsWith(".html") && path !== "print.html" && !path.startsWith("websandbox/"))
    .sort().map(path => path.split("/").map(encodeURIComponent).join("/"));
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    page.on("console", message => console.log(message.text()));
    await page.goto(url);
    if (!await page.evaluate(checkBook, paths)) process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

main(...process.argv.slice(2)).catch(error => { console.error(error); process.exitCode = 1; });

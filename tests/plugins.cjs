// UI checks for tests/book. The generic built-book checker never assumes a
// particular editor input, control or frame format.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { chromium } = require("playwright");

// Use the browser's actual download and clipboard, not the SDK's in-memory
// module. The second page gets just those two files and an empty document.
async function checkDownload(page, block, expected) {
  const panel = block.locator(".snippet-usage");
  assert.equal(await panel.count(), 0);
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    block.getByRole("button", { name: "Download WASM" }).click(),
  ]);
  assert.equal(download.suggestedFilename(), "example.wasm");
  const wasm = readFileSync(await download.path());
  await panel.getByRole("button", { name: "Copy JS" }).click();
  await panel.getByText("Copied!").waitFor();
  const js = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(js, await panel.locator("pre code").textContent());

  const standalone = await page.context().browser().newPage();
  try {
    const root = new URL("standalone/", page.url()).href;
    await standalone.route("**/*", route => {
      switch (route.request().url()) {
      case root: return route.fulfill({ contentType: "text/html", body: "<!doctype html>" });
      case root + "example.js": return route.fulfill({ contentType: "text/javascript", body: js });
      case root + "example.wasm": return route.fulfill({ contentType: "application/wasm", body: wasm });
      default: return route.abort();
      }
    });
    const logs = [];
    standalone.on("console", message => { if (message.type() === "log") logs.push(message.text()); });
    await standalone.goto(root);
    const frames = await standalone.evaluate(async () => {
      const { step } = await import("./example.js");
      if (!step) return;
      const first = step([1]);
      const next = step([0]);
      return [[...first], [...next]];
    });
    assert.deepEqual(frames ?? logs.join(""), expected);
    console.log("ok standalone Wasm + copied JS:", expected);
  } finally {
    await standalone.close();
  }
}

async function checkNoDownload(block) {
  assert.equal(await block.getByRole("button", { name: "Download WASM" }).count(), 0);
  assert.equal(await block.locator(".snippet-usage").count(), 0);
}

async function checkFolds(page, url) {
  const block = page.locator(".snippet:has(code.snippet-folds)");
  const read = block.locator("code.snippet-folds");
  const original = await block.locator("code.language-rust").textContent();
  const button = name => block.getByRole("button", { name, exact: true });
  assert.deepEqual(await read.locator("summary").allTextContents(), ["1 line", "Setup (1 line)", "3 lines"]);
  assert.match(await read.innerText(), /fn answer/);
  assert.doesNotMatch(await read.innerText(), /Display;|FOLD|const BASE|fn main/);
  const clipboard = () => page.evaluate(() => navigator.clipboard.readText());
  await read.hover();
  await button("Copy to clipboard").click();
  assert.equal(await clipboard(), original);

  await read.getByText("Setup (1 line)").press("Enter");
  await button("Edit").click();
  const edits = block.locator(".snippet-edits");
  const setup = edits.locator("details").filter({ hasText: "Setup" });
  const toggle = setup.locator("summary");
  const base = setup.locator("textarea");
  await edits.waitFor();
  assert.equal(await edits.locator("details[open]").count(), 1);
  assert.ok(await base.isVisible());
  await toggle.click();
  const show = edits.locator("textarea:visible").first();
  const from = await show.inputValue();
  const to = from.replace("value: {value}", "edited: {value}").replace("    println!", "    // extra line\n    println!");
  await show.fill(to);
  await button("Run").click();
  await block.getByText("edited: 42", { exact: true }).waitFor();
  assert.equal(await edits.locator("details[open]").count(), 0);
  await toggle.click();
  await base.fill('const BASE: i32 = "40";');
  await toggle.click();
  await button("Run").click();
  await button("Go to line 8").click();
  assert.equal(await edits.locator(".snippet-bad").textContent(), "8");
  assert.ok(await base.evaluate(input => input === document.activeElement && input.selectionStart === 0));
  await base.press("Control+z");
  assert.equal(await base.inputValue(), "const BASE: i32 = 40;");
  assert.equal(await show.inputValue(), to);
  await base.fill("const BASE: i32 = 43;");
  await toggle.click();
  await button("Copy all").click();
  await button("Copied!").waitFor();
  assert.equal(await clipboard(), original.replace(from, to).replace("= 40", "= 43"));
  await show.press("Control+Enter");
  await block.getByText("edited: 45", { exact: true }).waitFor();
  await checkDownload(page, block, "edited: 45\n");
  await button("Reset").click();
  await checkNoDownload(block);
  assert.equal(await block.locator("code.language-rust").textContent(), original);
  assert.ok(await read.isVisible());

  // The chapter has no runnable blocks; folding doesn't require isolation.
  await page.route("**/examples/reading.html", async route => {
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), "cross-origin-embedder-policy": "unsafe-none" } });
  });
  await page.goto(new URL("examples/reading.html", url).href);
  assert.equal(await page.evaluate(() => crossOriginIsolated), false);
  assert.equal(await page.locator(".snippet").count(), 0);
  assert.equal(await page.locator(".snippet-folds").count(), 1);
  const folds = page.locator(".snippet-folds");
  await folds.getByText("Entry point (4 lines)").click();
  assert.match(await folds.innerText(), /fn main/);
  assert.doesNotMatch(await folds.innerText(), /Hello from a hidden line/);
  await folds.hover();
  await page.getByRole("button", { name: "Show hidden lines" }).click();
  assert.match(await folds.innerText(), /Hello from a hidden line/);
  assert.doesNotMatch(await folds.innerText(), /use std/);
  console.log("ok folded reading, editing, diagnostics, copy, reset and static Rust");
}

async function main(url) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    const requests = [], errors = [];
    let programs = 0;
    page.on("request", request => {
      if (/\/websandbox\/(sdk|payload)\//.test(request.url())) requests.push(request.url());
    });
    page.on("worker", worker => { if (worker.url().endsWith("/snippet.js")) programs++; });
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url);
    const button = (block, name) => block.getByRole("button", { name, exact: true });
    const fragment = page.locator(".snippet").filter({ hasText: "let answer" });
    const editor = fragment.locator("textarea");
    async function checkResult(number) {
      await fragment.locator(".snippet-ok, .snippet-status.snippet-error").waitFor();
      assert.equal(await fragment.locator(".snippet-status").textContent(), "Finished", await fragment.innerText());
      assert.equal(await fragment.locator(".snippet-printed").textContent(), `${number}\n`);
      assert.equal(await fragment.locator(".snippet-view").textContent(), `Last number: ${number}`);
    }
    await button(fragment, "Run").click();
    await button(fragment, "Download and run").waitFor();
    await checkNoDownload(fragment);
    assert.deepEqual(requests, []);
    await button(fragment, "Download and run").click();
    await checkResult(42);
    await button(fragment, "Edit").click();
    const original = await editor.inputValue();
    assert.ok(!original.includes("fn main"));
    await editor.fill(`/* /* nested */ fn main() */\nlet _ = r#"fn main()"#;\nmod helper { fn main() {} }\n${original.replace("41", "16")}`);
    await editor.press("Control+Enter");
    await checkResult(17);
    await checkDownload(page, fragment, "17\n");
    await editor.fill('fn /* entry */ main() { println!("23"); }');
    await checkNoDownload(fragment);
    await button(fragment, "Run").click();
    await checkResult(23);
    await editor.fill('let n = 42;\nlet _: &str = n;');
    await button(fragment, "Run").click();
    await button(fragment, "Go to line 2").click();
    await checkNoDownload(fragment);
    assert.equal(await fragment.locator(".snippet-bad").textContent(), "2");
    assert.equal(await editor.evaluate(input => input.selectionStart), "let n = 42;\n".length);
    console.log("ok consent, fragment, live edits, explicit main, output and diagnostic link");

    const counter = page.locator(".snippet:has(code.simulation:not(.gravity))");
    await button(counter, "Run").click();
    await button(counter, "Add 2").click();
    await counter.getByText("2", { exact: true }).waitFor();
    await button(counter, "Stop").click();

    const gravity = page.locator(".snippet:has(code.gravity)");
    const before = programs;
    const score = count => gravity.getByText(`Kicks: ${count}`, { exact: true }).waitFor();
    await button(gravity, "Run").click();
    await score(0);
    const canvas = gravity.locator("canvas");
    assert.ok(await canvas.evaluate(c => c.getContext("2d").getImageData(c.width / 2, c.height - 12, 1, 1).data[3]));
    for (const count of [1, 2]) {
      await canvas.click();
      await score(count);
    }
    await checkDownload(page, gravity, [[5.75, 1], [11.25, 1]]);
    assert.equal(programs, before + 1);
    const old = await button(gravity, "Kick the ball").elementHandle();
    await button(gravity, "Stop").click();
    await gravity.getByText("Stopped", { exact: true }).waitFor();
    assert.ok(await old.isDisabled());
    await button(gravity, "Run").click();
    await score(0);
    assert.equal(programs, before + 2);
    assert.equal(await gravity.locator(".snippet-usage").count(), 0);
    assert.equal(await old.evaluate(button => button.isConnected), false);
    await canvas.click();
    await score(1);
    await button(gravity, "Stop").click();
    console.log("ok default and named renderers, Rust state across clicks, Stop and fresh rerun");
    await checkFolds(page, url);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

main(process.argv[3]).catch(error => { console.error(error); process.exitCode = 1; });

// Force a late notify from the previous chunk, without relying on worker timing.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const ack = new Int32Array(new SharedArrayBuffer(4));
const self = {};
const events = [];
const worker = readFileSync(new URL("../sdk/snippet.js", import.meta.url), "utf8");
runInNewContext(worker, {
  self, TextDecoder,
  WebAssembly: {
    instantiate(_, { websandbox }) {
      return { instance: { exports: {
        memory: { buffer: new TextEncoder().encode("ab").buffer },
        __websandbox_main() {
          websandbox.write(0, 1);
          websandbox.write(1, 1);
          return 0;
        },
        __websandbox_flush() {},
      } } };
    },
  },
  postMessage({ output }) {
    events.push(output ?? "done");
    if (output === "a") Atomics.store(ack, 0, 1); // Before the worker waits.
  },
  Atomics: {
    load: Atomics.load, store: Atomics.store,
    wait() {
      if (Atomics.load(ack, 0)) return "not-equal";
      if (events.at(-1) === "b") events.push("late notify for a");
      else {
        Atomics.store(ack, 0, 1);
        events.push("ack for b");
      }
      return "ok";
    },
  },
});
await self.onmessage({ data: { wasm: true, ack } });
assert.deepEqual(events, ["a", "b", "late notify for a", "ack for b", "done"]);

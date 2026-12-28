import { test } from "node:test";
import assert from "node:assert/strict";
import { DiagramCache } from "../src/utils/diagramCache.js";

function counted(limit = 10) {
  const cache = new DiagramCache(limit);
  const rendered = [];
  const draw = (key, id) =>
    cache.svgFor(key, id, async () => {
      rendered.push(key);
      return `<svg id="${id}"><marker id="${id}-end"/><path marker-end="url(#${id}-end)"/></svg>`;
    });
  return { cache, rendered, draw };
}

test("the same key renders once, and each use gets its own ids", async () => {
  const { rendered, draw } = counted();
  const first = await draw("a", "m-1");
  const second = await draw("a", "m-2");
  assert.deepEqual(rendered, ["a"]);
  assert.equal(second, first.replaceAll("m-1", "m-2"));
  assert.ok(!second.includes("m-1"));
});

test("a failed render is not kept", async () => {
  const { cache, rendered, draw } = counted();
  const fail = () => Promise.reject(new Error("bad syntax"));
  await assert.rejects(cache.svgFor("a", "m-1", fail), /bad syntax/);
  await draw("a", "m-2");
  assert.deepEqual(rendered, ["a"]);
});

test("the diagram used longest ago is dropped at the limit", async () => {
  const { rendered, draw } = counted(2);
  for (const [index, key] of ["a", "b", "a", "c", "a", "b"].entries()) {
    await draw(key, `m-${index}`);
  }
  assert.deepEqual(rendered, ["a", "b", "c", "b"]);
});

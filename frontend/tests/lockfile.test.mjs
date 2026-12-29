import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const lockfile = readFileSync(new URL("../yarn.lock", import.meta.url), "utf8");

// d3-transition adds `interrupt` to one copy of d3-selection. With a second copy, d3-zoom breaks the graph.
test("yarn.lock holds one version of d3-selection", () => {
  const versions = lockfile.match(/^"?d3-selection@.*\n {2}version ".*"$/gm);
  assert.equal(versions.length, 1, versions.join("\n"));
});

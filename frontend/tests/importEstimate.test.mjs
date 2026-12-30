import { test } from "node:test";
import assert from "node:assert/strict";
import {
  aboutCost,
  aboutTime,
  importEstimate,
} from "../src/utils/importEstimate.js";

test("a cost is never shown as zero", () => {
  assert.equal(aboutCost(0.0004), "under $0.01");
  assert.equal(aboutCost(0.226), "about $0.23");
  assert.equal(aboutCost(12), "about $12.00");
});

test("a time gets rougher as it gets longer", () => {
  for (const [seconds, text] of [
    [8, "under a minute"],
    [61, "about 1 min"],
    [991, "about 17 min"],
    [3599, "about 1 h"],
    [5400, "about 1 h 30 min"],
    [7200, "about 2 h"],
  ])
    assert.equal(aboutTime(seconds), text);
});

test("the estimate says what it does not know", () => {
  assert.equal(
    importEstimate(1, { cost: 0.0041, seconds: 2.4 }),
    "1 page · AI cost under $0.01 · under a minute"
  );
  assert.equal(
    importEstimate(42, { cost: 0.17, seconds: null }),
    "42 pages · AI cost about $0.17"
  );
  assert.equal(importEstimate(42, null), "42 pages · no cost estimate yet");
});

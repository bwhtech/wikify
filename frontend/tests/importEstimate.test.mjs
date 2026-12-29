import { test } from "node:test";
import assert from "node:assert/strict";
import {
  aboutCost,
  aboutTime,
  importEstimate,
} from "../src/utils/importEstimate.js";

test("a cost is never shown as zero", () => {
  assert.equal(aboutCost(0.0004), "less than $0.01");
  assert.equal(aboutCost(0.226), "about $0.23");
  assert.equal(aboutCost(12), "about $12.00");
});

test("a time gets rougher as it gets longer", () => {
  for (const [seconds, text] of [
    [8, "less than a minute"],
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
    "1 page. The AI work costs less than $0.01 and takes less than a minute, going by past documents."
  );
  assert.equal(
    importEstimate(42, { cost: 0.17, seconds: null }),
    "42 pages. The AI work costs about $0.17, going by past documents."
  );
  assert.equal(
    importEstimate(42, null),
    "42 pages. There is no cost estimate yet."
  );
});

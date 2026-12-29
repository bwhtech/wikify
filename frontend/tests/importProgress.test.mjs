import { test } from "node:test";
import assert from "node:assert/strict";
import {
  firstEstimate,
  queueText,
  remainingText,
  stepIndex,
  timeLeft,
} from "../src/utils/importProgress.js";

const estimate = { cost: 0.112, seconds: 240 };

test("only a known key points at a step", () => {
  assert.equal(stepIndex("read"), 0);
  assert.equal(stepIndex("build"), 4);
  for (const key of [
    "Queued",
    "Removing running furniture",
    "cancelled",
    "",
    null,
    undefined,
  ])
    assert.equal(stepIndex(key), -1);
});

test("the time left is never negative", () => {
  assert.equal(timeLeft(250), "about 4 min left");
  assert.equal(timeLeft(20), "less than a minute left");
  assert.equal(timeLeft(0), "");
  assert.equal(timeLeft(-90), "");
});

test("the queue gives a number only when the server knows it", () => {
  assert.match(queueText(null), /as soon as a background worker is free/);
  assert.match(queueText(undefined), /as soon as a background worker is free/);
  assert.match(queueText(0), /^It is next in the queue/);
  assert.match(queueText(1), /^1 job is ahead of it/);
  assert.match(queueText(12), /^12 jobs are ahead of it/);
});

test("the first estimate needs a timed document", () => {
  assert.equal(
    firstEstimate({ total: 40, finished: 0, estimate }),
    "The work takes about 4 min, going by past documents."
  );
  assert.equal(firstEstimate({ total: 40, finished: 0, estimate: null }), "");
  assert.equal(firstEstimate(null), "");
});

test("a retry says what it keeps and what the rest costs", () => {
  assert.equal(
    remainingText({ total: 40, finished: 12, estimate }, "Continue"),
    "Continue keeps 12 finished pages and goes on with the other 28. The AI work costs about $0.11 and takes about 4 min, going by past documents."
  );
  assert.equal(
    remainingText({ total: 40, finished: 0, estimate: null }, "Retry"),
    "No page is finished yet, so Retry starts with all 40 pages. There is no cost estimate yet."
  );
  assert.equal(
    remainingText({ total: 1, finished: 1, estimate }, "Retry"),
    "Retry keeps the 1 page. It only repeats the last steps, which need little AI work."
  );
  assert.equal(remainingText(null, "Retry"), "");
});

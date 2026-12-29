import assert from "node:assert/strict";
import test from "node:test";
import { sizeLimitMessage } from "../src/utils/fileSize.js";

const MB = 1024 * 1024;

test("a file over the limit gets a message with both sizes", () => {
  assert.equal(
    sizeLimitMessage({ size: 12.5 * MB }, 10 * MB),
    "This file is 12.5 MB; the limit is 10 MB."
  );
});

test("a file at the limit, or without a limit, gets no message", () => {
  assert.equal(sizeLimitMessage({ size: 10 * MB }, 10 * MB), "");
  assert.equal(sizeLimitMessage({ size: 10 * MB }, null), "");
});

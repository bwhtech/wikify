import { test } from "node:test";
import assert from "node:assert/strict";
import { failedUploads, uploadSummary } from "../src/utils/uploadSummary.js";

const row = (status, more = {}) => ({ status, error: "", ...more });
const offline = row("error", { error: "Could not reach the server." });
const damaged = row("error", {
  error: "This file is damaged.",
  isBadFile: true,
});

test("the title says where the whole queue is", () => {
  const uploaded = row("uploaded");
  for (const [rows, title] of [
    [[row("uploading"), row("pending")], "Uploading 2 PDFs"],
    [
      [row("uploading"), uploaded, uploaded, damaged],
      "2 of 4 PDFs uploaded, 1 failed",
    ],
    [[row("uploading"), uploaded, uploaded], "2 of 3 PDFs uploaded"],
    [[row("uploading"), damaged], "Uploading 1 PDF, 1 failed"],
    [[uploaded, uploaded], "2 PDFs ready"],
    [[uploaded, damaged, offline], "1 ready, 2 failed"],
    [[damaged], "1 upload failed"],
    [[{ ...uploaded, isSent: true }, damaged], "Starting 1 import"],
  ]) {
    assert.equal(uploadSummary(rows).title, title);
  }
  assert.equal(
    uploadSummary([uploaded], "No budget").title,
    "The import did not start"
  );
});

test("an error that every failed file shares is said once", () => {
  assert.equal(uploadSummary([offline, offline]).sharedError, offline.error);
  assert.equal(uploadSummary([offline, damaged]).sharedError, "");
  assert.equal(uploadSummary([offline]).sharedError, "");
  assert.equal(uploadSummary([damaged, damaged]).sharedError, "");
});

test("a queue without a good file can be dismissed", () => {
  assert.equal(uploadSummary([offline, damaged]).hasOnlyFailures, true);
  assert.equal(uploadSummary([offline, row("pending")]).hasOnlyFailures, false);
});

test("the queue offers an action only when it can do something", () => {
  const lost = uploadSummary([offline, offline]);
  assert.equal(lost.canRetryAll, true);
  assert.equal(lost.canRemoveRefused, false);
  assert.equal(uploadSummary([offline, damaged]).canRetryAll, false);
  assert.equal(uploadSummary([damaged, damaged]).canRemoveRefused, true);
  const mixed = uploadSummary([damaged, damaged, offline]);
  assert.equal(mixed.canRemoveRefused, false);
  const notStarted = uploadSummary([offline, offline, row("uploaded")], "No");
  assert.equal(notStarted.canRetryAll, false);
  assert.equal(notStarted.sharedError, "");
  const busy = uploadSummary([offline, offline, row("uploading")]);
  assert.equal(busy.canRetryAll, false);
  assert.equal(busy.canRemoveRefused, false);
});

test("a toast names the files that failed", () => {
  const failed = (...names) =>
    failedUploads(names.map((name) => ({ ...offline, name })));
  assert.equal(failedUploads([row("uploaded")]), "");
  const reason = offline.error;
  assert.equal(failed("a.pdf"), `a.pdf was not uploaded. ${reason}`);
  assert.equal(failed("a", "b", "c"), `3 uploads failed: a, b, c. ${reason}`);
  assert.equal(
    failed("a", "b", "c", "d"),
    `4 uploads failed: a, b and 2 more. ${reason}`
  );
  const mixed = [
    { ...offline, name: "a" },
    { ...damaged, name: "b" },
  ];
  assert.equal(failedUploads(mixed), "2 uploads failed: a, b.");
});

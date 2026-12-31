import { test } from "node:test";
import assert from "node:assert/strict";
import {
  countText,
  noMatchCopy,
  readFilters,
} from "../src/utils/documentFilters.js";

test("filters come from the URL", () => {
  assert.deepEqual(
    readFilters({ q: " fee rules ", status: "In Review", upload: "1" }),
    {
      search: "fee rules",
      status: "In Review",
    }
  );
  assert.deepEqual(readFilters({}), { search: "", status: "" });
});

test("a URL value the page does not know is no filter", () => {
  assert.deepEqual(readFilters({ q: ["a", "b"], status: "Parsed" }), {
    search: "",
    status: "",
  });
  assert.deepEqual(readFilters({ status: ["Failed", "Queued"] }), {
    search: "",
    status: "",
  });
});

test("the no-match button names what it clears", () => {
  assert.equal(
    noMatchCopy({ search: "fee", status: "" }).button,
    "Clear search"
  );
  assert.equal(
    noMatchCopy({ search: "", status: "Failed" }).button,
    "Clear filter"
  );
  assert.equal(
    noMatchCopy({ search: "fee", status: "Failed" }).button,
    "Clear all"
  );
  assert.match(noMatchCopy({ search: "fee", status: "" }).title, /“fee”/);
});

test("the count says how many of all documents match", () => {
  assert.equal(countText({ shown: 1, total: 1 }), "1 document");
  assert.equal(
    countText({ shown: 0, total: 12, isFiltered: true }),
    "0 of 12 documents"
  );
  assert.equal(
    countText({ shown: 50, total: 1234, isFiltered: true }),
    `50 of ${(1234).toLocaleString()} documents`
  );
});

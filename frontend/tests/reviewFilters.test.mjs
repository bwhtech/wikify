import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ALL,
  matchesFilter,
  spotFilters,
} from "../src/components/review/filters.js";

const spot = (severity, category) => ({ severity, category });

test("each filter carries the count of the spots it shows", () => {
  const issues = [
    spot("blocks", "tables"),
    spot("blocks", "text"),
    spot("review", "tables"),
    spot("review", "document"),
  ];
  const filters = spotFilters(issues);
  assert.deepEqual(
    filters.map(({ key, count }) => [key, count]),
    [
      [ALL, 4],
      ["blocks", 2],
      ["text", 1],
      ["tables", 2],
      ["document", 1],
    ]
  );
  for (const { key, count } of filters)
    assert.equal(
      issues.filter((issue) => matchesFilter(issue, key)).length,
      count
    );
});

test("spots that are all alike get no filters", () => {
  assert.deepEqual(spotFilters([]), []);
  assert.deepEqual(spotFilters([spot("review", "text")]), []);
  assert.deepEqual(
    spotFilters([spot("blocks", "text"), spot("blocks", "text")]),
    []
  );
});

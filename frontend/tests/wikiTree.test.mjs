import { test } from "node:test";
import assert from "node:assert/strict";
import {
  countSpots,
  groupNames,
  keyAction,
  pathTo,
  rowIndent,
  rowSpots,
  treeRows,
} from "../src/utils/wikiTree.js";

const page = (name, title, children = []) => ({ name, title, children });
const TREE = [
  page("intro", "Introduction"),
  page("kidney", "Kidney", [
    page("filter", "Filtration", [page("rate", "Filtration rate")]),
    page("salts", "Salts"),
  ]),
  page("bladder", "Bladder", [page("nerves", "Nervès of the bladder")]),
];
const names = (rows) => rows.map((row) => row.name);

test("every row is listed with its level and place among its siblings", () => {
  const rows = treeRows(TREE);
  assert.deepEqual(names(rows), [
    "intro",
    "kidney",
    "filter",
    "rate",
    "salts",
    "bladder",
    "nerves",
  ]);
  const salts = rows.find((row) => row.name === "salts");
  assert.deepEqual(
    [salts.level, salts.position, salts.siblings, salts.parent],
    [2, 2, 2, "kidney"]
  );
});

test("a closed group hides everything below it", () => {
  const rows = treeRows(TREE, { closed: new Set(["kidney"]) });
  assert.deepEqual(names(rows), ["intro", "kidney", "bladder", "nerves"]);
  assert.equal(rows[1].expanded, false);
  assert.equal(rows[0].hasChildren, false);
});

test("a filter keeps the parents of a match and drops the rest", () => {
  const rows = treeRows(TREE, { query: " RATE " });
  assert.deepEqual(names(rows), ["kidney", "filter", "rate"]);
  assert.deepEqual([rows[1].position, rows[1].siblings], [1, 1]);
  assert.deepEqual(names(treeRows(TREE, { query: "nothing" })), []);
  assert.equal(treeRows(TREE, { query: "  " }).length, 7);
});

test("a matching group keeps its pages, and accents do not matter", () => {
  assert.deepEqual(names(treeRows(TREE, { query: "kidney" })), [
    "kidney",
    "filter",
    "rate",
    "salts",
  ]);
  assert.deepEqual(names(treeRows(TREE, { query: "nerves" })), [
    "bladder",
    "nerves",
  ]);
});

test("the path runs from the top group to the page", () => {
  assert.deepEqual(pathTo(TREE, "rate"), ["kidney", "filter", "rate"]);
  assert.deepEqual(pathTo(TREE, "gone"), []);
  assert.deepEqual(groupNames(TREE), ["kidney", "filter", "bladder"]);
});

test("the keys follow the WAI-ARIA tree pattern", () => {
  const rows = treeRows(TREE, { closed: new Set(["bladder"]) });
  const cases = [
    ["intro", "ArrowDown", { focus: "kidney" }],
    ["intro", "ArrowUp", null],
    ["bladder", "ArrowDown", null],
    ["salts", "Home", { focus: "intro" }],
    ["intro", "End", { focus: "bladder" }],
    ["bladder", "ArrowRight", { toggle: "bladder" }],
    ["kidney", "ArrowRight", { focus: "filter" }],
    ["salts", "ArrowRight", null],
    ["kidney", "ArrowLeft", { toggle: "kidney" }],
    ["rate", "ArrowLeft", { focus: "filter" }],
    ["intro", "ArrowLeft", null],
    ["intro", "a", null],
    ["gone", "ArrowDown", null],
  ];
  for (const [name, key, expected] of cases)
    assert.deepEqual(keyAction(rows, name, key), expected, `${key} on ${name}`);
});

test("a closed group counts the spots it hides, an open one only its own", () => {
  const spot = (wiki_document, severity) => ({
    severity,
    target: { wiki_document },
  });
  const spots = countSpots([
    spot("rate", "blocks"),
    spot("rate", "review"),
    spot("salts", "review"),
    spot("kidney", "review"),
    spot(null, "blocks"),
  ]);
  const kidney = (closed) =>
    rowSpots(
      treeRows(TREE, { closed: new Set(closed) }).find(
        (row) => row.name === "kidney"
      ),
      spots
    );
  assert.deepEqual(spots.get("rate"), { count: 2, blocks: 1 });
  assert.deepEqual(kidney([]), { count: 1, blocks: 0 });
  assert.deepEqual(kidney(["kidney"]), { count: 4, blocks: 1 });
});

test("the indent grows with the level but never eats the column", () => {
  const indents = Array.from({ length: 20 }, (_, i) => rowIndent(i + 1));
  assert.equal(indents[0], 0);
  assert.ok(indents.slice(0, 8).every((x, i) => !i || x > indents[i - 1]));
  assert.ok(Math.max(...indents) <= 60);
});

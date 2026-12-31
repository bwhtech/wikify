import { test } from "node:test";
import assert from "node:assert/strict";
import {
  dropTarget,
  groupsFor,
  moveNode,
  placeOf,
} from "../src/utils/treeMoves.js";
import { treeRows } from "../src/utils/wikiTree.js";

const page = (name) => ({ name, title: name, is_group: 0, children: [] });
const group = (name, ...children) => ({
  name,
  title: name,
  is_group: 1,
  children,
});
const TREE = [
  page("intro"),
  group("kidney", group("filter", page("rate")), page("salts")),
  group("empty"),
  page("end"),
];
const shape = (nodes) =>
  nodes
    .map(({ name, children }) =>
      children.length ? `${name}(${shape(children)})` : name
    )
    .join(" ");
const drop = (name, over, ratio, dx, closed = []) => {
  const rows = treeRows(TREE, { closed: new Set(closed) });
  const target = dropTarget(rows, name, { over, ratio, dx });
  return target && [target.parent, target.index, target.edge, target.level];
};

test("a page knows its group and its place in it", () => {
  assert.deepEqual(placeOf(TREE, "salts"), {
    parent: "kidney",
    index: 1,
    count: 2,
  });
  assert.deepEqual(placeOf(TREE, "end"), { parent: null, index: 3, count: 4 });
  assert.equal(placeOf(TREE, "gone"), null);
});

test("a move changes the order, the group, or takes a whole group along", () => {
  const moved = (name, parent, index) =>
    shape(moveNode(TREE, { name, parent, index }));
  assert.equal(
    moved("end", null, 0),
    "end intro kidney(filter(rate) salts) empty"
  );
  assert.equal(
    moved("rate", "empty", 0),
    "intro kidney(filter salts) empty(rate) end"
  );
  assert.equal(
    moved("kidney", "empty", 0),
    "intro empty(kidney(filter(rate) salts)) end"
  );
  assert.equal(shape(TREE), "intro kidney(filter(rate) salts) empty end");
});

test("a move that cannot be is no move", () => {
  for (const change of [
    { name: "kidney", parent: "filter", index: 0 },
    { name: "kidney", parent: "kidney", index: 0 },
    { name: "gone", parent: null, index: 0 },
    { name: "end", parent: "gone", index: 0 },
  ])
    assert.equal(moveNode(TREE, change), TREE);
});

test("the groups to move into leave out the page's own group and what is in it", () => {
  const names = (name) => groupsFor(TREE, name).map((found) => found.name);
  assert.deepEqual(names("salts"), ["filter", "empty"]);
  assert.deepEqual(names("kidney"), ["empty"]);
  assert.deepEqual(groupsFor(TREE, "end")[1], {
    name: "filter",
    title: "filter",
    path: ["kidney"],
  });
});

test("a row drops above, below or inside the row under the pointer", () => {
  assert.deepEqual(drop("end", "intro", 0.2), [null, 0, "before", 1]);
  assert.deepEqual(drop("end", "intro", 0.8), [null, 1, "after", 1]);
  assert.deepEqual(drop("end", "empty", 0.5), ["empty", 0, "inside", 2]);
  assert.deepEqual(drop("end", "kidney", 0.5), ["kidney", 2, "inside", 2]);
  // Under an open group's title comes its first page.
  assert.deepEqual(drop("end", "kidney", 0.9), ["kidney", 0, "after", 2]);
  assert.deepEqual(drop("end", "kidney", 0.9, 0, ["kidney"]), [
    null,
    2,
    "after",
    1,
  ]);
});

test("moving sideways picks the level at the end of a group", () => {
  assert.deepEqual(drop("intro", "salts", 0.9), [null, 1, "after", 1]);
  assert.deepEqual(drop("intro", "salts", 0.9, 14), ["kidney", 2, "after", 2]);
  assert.deepEqual(drop("intro", "salts", 0.9, 90), ["kidney", 2, "after", 2]);
  // Pulled left on its own row, the last page of a group leaves it.
  assert.deepEqual(drop("salts", "salts", 0.5, -14), [null, 2, "after", 1]);
});

test("a row has no target where it already is or in its own pages", () => {
  assert.equal(drop("salts", "salts", 0.5), null);
  assert.equal(drop("salts", "kidney", 0.5), null);
  assert.equal(drop("kidney", "rate", 0.5), null);
  assert.equal(drop("intro", "kidney", 0.1), null);
  assert.equal(dropTarget([], "intro", { over: "end", ratio: 0.5 }), null);
});

test("a drop lands where the move puts the page", () => {
  const rows = treeRows(TREE);
  for (const dragged of rows)
    for (const over of rows)
      for (const ratio of [0.1, 0.5, 0.9])
        for (const dx of [-30, 0, 30]) {
          const target = dropTarget(rows, dragged.name, {
            over: over.name,
            ratio,
            dx,
          });
          if (!target) continue;
          const moved = moveNode(TREE, target);
          const { parent, index } = placeOf(moved, dragged.name);
          assert.deepEqual([parent, index], [target.parent, target.index]);
          assert.equal(treeRows(moved).length, rows.length);
        }
});

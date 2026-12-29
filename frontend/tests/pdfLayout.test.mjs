import { test } from "node:test";
import assert from "node:assert/strict";
import {
  END_SPACE,
  PAGE_GAP,
  isPageNumber,
  layoutPages,
  mostVisiblePage,
  nearestPage,
  nextZoom,
  offsetOf,
  pageScrollTop,
  pagesBetween,
  placeAt,
  regionScrollLeft,
} from "../src/utils/pdfLayout.js";

const PORTRAIT = [600, 900];
const LANDSCAPE = [900, 300];

function rows(...sizes) {
  return sizes.map(([width, height], index) => ({
    page_no: index + 1,
    image_width: width,
    image_height: height,
  }));
}

const mixed = layoutPages(rows(PORTRAIT, LANDSCAPE, PORTRAIT), 300);

test("each page keeps its own shape and starts under the one before it", () => {
  assert.deepEqual(
    mixed.boxes.map(({ pageNo, top, height }) => [pageNo, top, height]),
    [
      [1, 16, 450],
      [2, 482, 100],
      [3, 598, 450],
    ]
  );
  assert.equal(mixed.height, 598 + 450 + END_SPACE);
});

test("a page without a size takes the shape of its loaded image, else of the first known page", () => {
  const pages = rows(PORTRAIT, [0, 0], [0, 0]);
  const { boxes } = layoutPages(pages, 300, new Map([[3, 1]]));
  assert.deepEqual(
    boxes.map((box) => box.height),
    [450, 450, 300]
  );
});

test("no pages take no room", () => {
  assert.deepEqual(layoutPages([], 300), { boxes: [], width: 300, height: 0 });
  assert.equal(nearestPage([], 1), undefined);
  assert.equal(placeAt([], 0), null);
  assert.equal(mostVisiblePage([], 0, 100), null);
});

test("only the pages that touch the range are listed", () => {
  const { boxes } = layoutPages(rows(...Array(398).fill(PORTRAIT)), 300);
  const numbers = (from, to) =>
    pagesBetween(boxes, from, to).map((b) => b.pageNo);
  assert.deepEqual(numbers(-900, 500), [1, 2]);
  assert.deepEqual(numbers(467, 481), []);
  const middle = boxes[199].top;
  assert.deepEqual(numbers(middle, middle + 900), [200, 201]);
  assert.deepEqual(numbers(boxes[397].top, 1e9), [398]);
});

test("the current page is the one with the largest visible area", () => {
  assert.equal(mostVisiblePage(mixed.boxes, 0, 400), 1);
  assert.equal(mostVisiblePage(mixed.boxes, 460, 640), 2);
  assert.equal(mostVisiblePage(mixed.boxes, 460, 900), 3);
});

test("a place survives a zoom at every level, with mixed page sizes", () => {
  const pages = rows(PORTRAIT, LANDSCAPE, PORTRAIT, LANDSCAPE);
  const before = layoutPages(pages, 400);
  const place = placeAt(before.boxes, before.boxes[2].top + 150);
  for (const zoom of [0.5, 1, 1.25, 4]) {
    const after = layoutPages(pages, 400 * zoom);
    const offset = offsetOf(after.boxes, place);
    assert.ok(Math.abs(offset - (after.boxes[2].top + 150 * zoom)) < 1);
  }
});

test("a page outside the document becomes the nearest one", () => {
  const { boxes } = mixed;
  assert.equal(nearestPage(boxes, 999).pageNo, 3);
  assert.equal(nearestPage(boxes, -2).pageNo, 1);
  assert.equal(nearestPage(boxes, NaN).pageNo, 1);
});

test("a page scrolls to its top, or to its region when that is below the fold", () => {
  const box = { top: 1000, height: 2000 };
  const region = (y0, y1) => ({ box: [0, y0, 1, y1] });
  assert.equal(pageScrollTop(box, null, 800), 1000 - PAGE_GAP);
  assert.equal(pageScrollTop(box, region(0.1, 0.2), 800), 1000 - PAGE_GAP);
  assert.equal(
    pageScrollTop(box, region(0.8, 0.9), 800),
    1000 + 1800 + END_SPACE - 800
  );
  // Taller than the view: its start matters more than its end.
  assert.equal(
    pageScrollTop(box, region(0.5, 1), 800),
    1000 + 1000 - 2 * PAGE_GAP
  );
});

test("a zoomed page scrolls sideways only when its region is outside the view", () => {
  const layout = { width: 1000 };
  assert.equal(regionScrollLeft(layout, { box: [0.1, 0, 0.3, 1] }, 500, 0), 0);
  assert.equal(
    regionScrollLeft(layout, { box: [0.7, 0, 0.9, 1] }, 500, 0),
    432
  );
  assert.equal(
    regionScrollLeft(layout, { box: [0.1, 0, 0.3, 1] }, 500, 400),
    100
  );
});

test("zoom steps through the levels and stops at the ends", () => {
  assert.equal(nextZoom(1, 1), 1.25);
  assert.equal(nextZoom(1, -1), 0.75);
  assert.equal(nextZoom(4, 1), 4);
  assert.equal(nextZoom(0.5, -1), 0.5);
});

test("only a whole number inside the document is a page number", () => {
  for (const text of ["1", " 12 ", "60"])
    assert.ok(isPageNumber(text, 60), text);
  for (const text of ["", "0", "61", "-1", "2.5", "1e1", "abc"])
    assert.ok(!isPageNumber(text, 60), text);
});

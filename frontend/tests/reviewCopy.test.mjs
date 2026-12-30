import { test } from "node:test";
import assert from "node:assert/strict";
import {
  aiWorkText,
  applyBlocker,
  autoFixText,
  spotAnnouncement,
} from "../src/components/review/copy.js";

const FREE = { pages: 0, cost: 0, seconds: 0 };

test("a fix says what its AI work costs, or that it is free", () => {
  assert.equal(aiWorkText(FREE), "It makes no AI call, so it is free.");
  assert.equal(
    aiWorkText({ pages: 1, cost: 0.004, seconds: 20 }),
    "AI reads 1 PDF page again. This takes less than a minute and costs less than $0.01, going by past documents. A page with many visuals can cost several times more."
  );
});

test("an unknown cost or time is not made up", () => {
  assert.equal(
    aiWorkText({ pages: 3, cost: null, seconds: 60 }),
    "AI reads 3 PDF pages again. This takes about 1 min. There is no cost estimate yet."
  );
  assert.equal(
    aiWorkText({ pages: 12, cost: 0.05, seconds: null }),
    "AI reads 12 PDF pages again. This costs about $0.05, going by past documents. A page with many visuals can cost several times more."
  );
  assert.equal(
    aiWorkText({ pages: 12, cost: null, seconds: null }),
    "AI reads 12 PDF pages again. There is no cost estimate yet."
  );
});

test("the auto-fix text counts the free and the paid fixes", () => {
  const spots = [{ uses_ai: true }, { uses_ai: false }, { uses_ai: false }];
  const ai = { pages: 1, cost: null, seconds: null };
  assert.equal(
    autoFixText({ spots: spots.slice(1), ai: FREE, ai_stopped: null }),
    "These fixes make no AI call, so they are free."
  );
  assert.equal(
    autoFixText({ spots, ai, ai_stopped: null }),
    "1 fix needs AI, marked below. The other 2 are free. AI reads 1 PDF page again. There is no cost estimate yet."
  );
  assert.equal(
    autoFixText({ spots, ai, ai_stopped: "The limit is reached." }),
    "1 fix needs AI, marked below. The other 2 are free. The limit is reached. Until then, those spots stay open."
  );
});

test("a spot is announced with its place in the queue and on the pages", () => {
  const issue = {
    severity: "blocks",
    title: "A table lost its header line",
    target: { section: "Doses", page_no: 4, page_end: 6 },
  };
  assert.equal(
    spotAnnouncement(issue, 2, 5),
    "Spot 2 of 5. Blocks publishing. A table lost its header line. Wiki page Doses. PDF pages 4 to 6."
  );
  assert.equal(
    spotAnnouncement(
      { ...issue, status: "settled", target: { page_no: 4 } },
      0,
      5
    ),
    "Done. A table lost its header line. PDF page 4."
  );
});

test("Apply fix says what is missing", () => {
  const issue = { target: { wiki_document: "w1" } };
  assert.equal(
    applyBlocker({ issue, fix: { on_request: false }, canAsk: true }),
    ""
  );
  assert.match(
    applyBlocker({ issue, fix: { on_request: true } }),
    /Re-read the page first/
  );
  assert.match(applyBlocker({ issue, canAsk: true }), /Ask the assistant/);
  assert.match(
    applyBlocker({ issue, canAsk: false }),
    /Change the page yourself/
  );
  assert.doesNotMatch(
    applyBlocker({ issue: { target: {} }, canAsk: false }),
    /yourself/
  );
});

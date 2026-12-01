# Wikify 0.8: Wiki First

Parsing a PDF ends in a draft wiki, not in a review screen. The user reviews and fixes
the wiki itself, side by side with the PDF, and publishes it when it is ready.

Prototype: https://sketch.netchamp.dev/u/gajjug004/wikify-review-flow

## The gap

Today the content lives in three places, and the user walks through each one:

| Step | Where the content lives | Status |
|---|---|---|
| Parse and remediate | `Source Page.markdown` | `Parsing`, `Remediating`, `Review` |
| Arrange and type the tree | `Source Section` | `Tree Review`, `Graphed` |
| Generate the wiki | `Wiki Document.content` | `Generating Wiki`, `Completed` |

This causes three problems:

1. **Nine statuses for one job.** The user only cares whether the document is being
   processed, needs their review, or is live. `Review`, `Tree Review` and `Graphed`
   all mean "waiting for you".
2. **Fixes land in the wrong place.** The review queue fixes `Source Page` and
   `Source Section` rows. The user sees the result only after they generate the wiki.
   If they edit the wiki and then regenerate, those edits are lost.
3. **Too many tabs.** Review, PDF, Pages, Wiki and Logs. The PDF and Pages tabs exist
   only so the user can compare a page with its parse. The review screen needs that
   comparison, not a separate tab.

## What 0.8 changes

- **Four statuses:** Processing, In Review, Published, Failed.
- **Parsing generates the wiki.** The parse job ends by writing an unpublished Wiki
  Space. The import lands in In Review with a wiki the user can already read.
- **The wiki is the source of truth.** After the draft wiki exists, every fix edits
  `Wiki Document.content`. `Source Page` and `Source Section` become a read-only record
  of what the parser saw.
- **Three tabs:** Overview, Wiki, Logs. Overview is the review queue with the PDF page
  on the right. The PDF and Pages tabs go away.
- **The assistant fixes the wiki.** Apply fix, Fix all and free-text instructions all
  run the agent against the wiki page that holds the problem.
- **Publish warns, it does not block.** Publishing with open blocking spots asks for a
  red confirm ("Publish anyway").

The behavior is in [`01-wiki-first.md`](01-wiki-first.md). The delivery order is in
[`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md).

## Principles

1. **One copy of the content.** Once the wiki exists, nothing writes content anywhere
   else. No code path regenerates the wiki over user or agent edits.
2. **Issues are still derived, decisions are still stored.** 0.7 detection stays.
   Each issue now points at the wiki page that holds it, and a fix records a decision
   with the content before and after, so it can be undone.
3. **Preview before apply.** The user sees the diff the agent will write before the
   wiki page changes. Fix all is the one bulk path, and it logs every change.
4. **Plain words.** Status names, issue titles and confirms are written for someone who
   has never seen the pipeline.

## Decisions

| # | Decision | Answer |
|---|---|---|
| D1 | Name of the status while jobs run | **Processing**. The stage (Parsing, Improving pages, Building wiki) shows in `stage_label`. |
| D2 | Publish with blocking spots open | Allowed after a red confirm. |
| D3 | Fix all | Kept. Applies the recommended fix to every open spot that has one. |
| D4 | Where the draft wiki lives | One unpublished Wiki Space per import, created by the parse job. |
| D5 | Edits after publish | Overview becomes read-only. The user edits in the Wiki app. |
| D6 | Tree Review (drag the section tree) | Removed. The user reorders pages in the Wiki tab or the Wiki app. |

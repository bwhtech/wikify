# 0.8 Implementation Plan: Tracer-Bullet Slices

Numbering continues the spine (0.7 ended at 35). This release starts at **36**. Each
slice cuts through every layer it touches and ends in something you can demo.

> The behavior is defined in [`01-wiki-first.md`](01-wiki-first.md). This file sets
> only the delivery order.

## Slice map

| # | Slice | Type | Blocked by | Status |
|---|---|---|---|---|
| 36 | Statuses: the four new options, `stage_label` per stage, the migration patch, badges on cards and the header | AFK | none | ✅ |
| 37 | Draft wiki at parse end: `generate_wiki` writes drafts, the Building wiki stage, `wiki_space` set by the job, the patch builds drafts for imports in review, `publish` API and the confirm | HITL | 36 | ✅ |
| 38 | Three tabs: Overview with the PDF pane, Wiki tab on `Wiki Document`, Logs, route redirects, issue `target.wiki_document` for the tree dots, remove PDF, Pages, tree editing and the space picker | HITL | 37 | ✅ |
| 39 | Fixes on the wiki: lint on wiki content, decision before and after, `apply` writes the wiki, Undo, Ask the assistant with wiki tools only | HITL | 38 | ✅ |
| 40 | Agent and cleanup: wiki tree and edit tools replace section tools, Fix all job, Retry on Failed, remove dead APIs, components and the stale tree and crop e2e specs | HITL | 39 | ✅ |

36 ships alone: users see four clear statuses at once. 37 is the core change. After
it, every new import lands on a readable draft wiki. 38 and 39 move review onto that
wiki. 40 removes the old paths.

---

## Verification

Same protocol as 0.7 on **`wikify.localhost`** (log in as `Administrator`). `bench start`
must run for slices 37, 39 and 40 (jobs and realtime).
`bench --site wikify.localhost run-tests --app wikify` and
`npm --prefix frontend test` stay green throughout.

| Check | Expect |
|---|---|
| `bench migrate` on the current site | Every import maps to one of the four statuses. Imports that were in review get a draft Wiki Space within a few minutes. |
| Fresh import of the Obstetrics PDF | Card shows Processing with the stage, then In Review. The Wiki tab shows the unpublished draft. |
| Open a blocking spot and apply its fix | The diff shows, the wiki page changes, the spot moves to Done, Logs has the line. Undo restores the page. |
| Fix all | N matches the open spots with a recommended fix. Each gets a decision. |
| Publish with a blocking spot open | Red "Publish anyway" confirm. After it, the space opens publicly and the Overview is read-only. |
| Old links `/import/<name>/review?item=<id>` and `/import/<name>/pdf` | Land on Overview with the spot open. |
| Phone width (390 px) | Overview stacks the PDF under the item, no horizontal scroll. |

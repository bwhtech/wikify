# 0.9 Implementation Plan: Tracer-Bullet Slices

Numbering continues the spine (0.8 ended at 40). This release starts at **41**. Each
slice cuts through every layer it touches and ends in something you can demo.

> The behavior is defined in [`01-review-workspace.md`](01-review-workspace.md). This
> file sets only the delivery order.

## Slice map

| # | Slice | Type | Blocked by | Status |
|---|---|---|---|---|
| 41 | Split workspace: the Wiki tab gets the PDF pane, continuous PDF scroll with lazy images, resizable and collapsible divider saved per browser, wiki page selection scrolls the PDF, flagged pages from open spots | HITL | none | ✅ |
| 42 | Review tray: open and done lists, select a spot to open its wiki page and PDF page with regions, Apply fix, Mark as fine, Other fixes, Undo toast, Fix all, assistant input, Re-read page, keyboard. Processing and failed states in the workspace. Remove the Overview tab (`OverviewTab`, `ReviewDashboard`, `ReviewItem`) and redirect `overview` to `wiki` | HITL | 41 | ✅ |
| 43 | Live preview: `preview_fix` with the block diff in `engine/review/preview.py`, hover and focus preview with the 120 ms delay, pin on click, preview cache, fingerprint on apply | HITL | 42 | ✅ |
| 44 | Phones and polish: tree dropdown, PDF sheet, docked tray, Playwright suite, dark mode pass | HITL | 43 | |

41 ships alone: the user can compare the wiki with the PDF at once. 42 moves every
review action into the tray. 43 is the core change: the user sees a fix before it is
applied. 44 finishes the phone layout and the tests.

---

## Verification

Same protocol as 0.8 on **`wikify.localhost`** (log in as `Administrator`). `bench start`
must run for slices 42 and 43 (jobs and realtime).
`bench --site wikify.localhost run-tests --app wikify` and
`npm --prefix frontend test` stay green throughout.

After each slice, take screenshots at 1440 px and 390 px, light and dark, and compare
them with the prototype (variant Quiet).

| Check | Expect |
|---|---|
| Open the Nephrology import (398 pages) | The PDF pane scrolls smoothly. The network panel shows images load as they come into view, not all at once. |
| Drag the divider, collapse the PDF, reload | The width and the collapsed state survive the reload. |
| Fresh import of the Obstetrics PDF, In Review | Flagged pages have outlines and badges. The tab bar count matches `get_review.summary`. |
| Hover a lint spot | The table renders fixed with a green highlight. Nothing is written: the page's `modified` is unchanged. |
| Click the spot, then Apply fix | The wiki page changes, the toast offers Undo, the next spot is selected, Activity has the step. |
| Edit the page in another tab between preview and apply | Apply refuses with the "changed" message. |
| Hover a low-score page spot | "Preview needs a re-read". Re-read page runs the job, then the new reading previews. |
| Old link `/import/<name>/overview?spot=<id>` | Lands on the workspace with the spot selected. |
| Published import | Same workspace, no tray, the header badge says Published. |
| Phone width (390 px) | No horizontal scroll. The tray docks to the bottom. The PDF opens as a sheet. |

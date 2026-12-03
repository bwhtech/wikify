# Wikify 0.9: Review Workspace

The user reviews the draft wiki in one screen. The wiki is on the left, the source PDF
is on the right, and the open spots float in a tray at the bottom. Hovering a fix shows
the change on the wiki before it is applied.

Prototype: https://sketch.netchamp.dev/u/gajjug004/wikify-pdf-review-workspace
(variant **Quiet**).

## The gap

0.8 made the wiki the source of truth, but the screens still follow the old queue:

| Today | Problem |
|---|---|
| Overview tab: a KPI row and a grouped list of spots, then a separate item screen per spot | The user reads a list about the wiki instead of the wiki. They see the result of a fix only after they open the Wiki tab. |
| Wiki tab: the page tree and the rendered page | No PDF next to it, so the user cannot check a page against its source. |
| PDF pane: one page at a time with a page-number strip | The user clicks page by page. The strip is noise on long documents. Pages that the parser could not read look like every other page. |
| Fix preview: a markdown diff on the item screen | The user sees raw markdown, not the page their readers will see. |

## What 0.9 changes

- **One workspace.** The Overview and Wiki tabs merge into one **Wiki** tab. The tabs
  are now Wiki and Activity (see [`02-activity.md`](02-activity.md)).
- **Wiki left, PDF right.** The PDF pane is resizable and collapsible, like the Desk
  sidebar. It scrolls through every page of the PDF.
- **Flagged pages stand out.** A page with an open spot has an amber outline and a
  badge in the PDF. The region the spot is about is outlined on the page.
- **A floating review tray.** The open spots sit in a tray at the bottom center of the
  wiki pane. The tray holds every review action: apply, mark as fine, other fixes, ask
  the assistant, Fix all, undo.
- **Live preview.** Hovering or focusing a spot shows its recommended fix on the
  rendered wiki page, with the change highlighted. The PDF scrolls to the source page.
- **Removed:** the KPI row, the grouped queue, the item screen and the page-number strip.

The behavior is in [`01-review-workspace.md`](01-review-workspace.md). The delivery
order is in [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md).

## Principles

1. **Show the wiki, not a report about it.** The rendered page is always on screen.
   Every review action changes what the user is looking at.
2. **Preview is free.** A hover never writes. A preview that needs no model call is
   instant. A preview that needs a model call runs only when the user asks for it.
3. **The source is one glance away.** Every spot, wiki page and flagged page maps to a
   PDF page, and the PDF pane follows the user's focus.
4. **No new backend model.** Issues, suggestions, decisions, undo and Fix all stay as
   0.8 built them. 0.9 adds one read-only preview endpoint.

## Decisions

| # | Decision | Answer |
|---|---|---|
| D1 | Tabs | **Wiki** and **Activity**. Wiki is the default. `overview` redirects to `wiki` and `logs` to `activity`. |
| D2 | Where the tray floats | Bottom center of the wiki pane, so it never covers the PDF highlight. With the PDF collapsed, the wiki pane is full width and the tray is centered on the screen. |
| D3 | What a hover previews | The spot's recommended fix. Another fix previews once the user picks it in the fix menu. |
| D4 | Hover versus click | Hover previews and lets go when the pointer leaves the tray. Click pins the spot: the preview stays until the user applies, skips or presses Escape. |
| D5 | PDF pane default | Open at 44% of the workspace on desktop. Collapsed on phones. Width and open state are saved per browser. |
| D6 | Prototype variant | **Quiet**. Atlas and Focus are not built. |
| D7 | Published imports | Same workspace. The tray is hidden. The header badge shows the status, so the wiki pane has no status note. |

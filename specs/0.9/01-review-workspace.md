# 0.9: Review Workspace

> This is the behavior spec. The delivery order is in
> [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md) (slices 41 to 44).

## 1. Layout

`/import/:name/wiki` shows the workspace under the import header and tabs.

```
┌──────────────────────────────────────────────────────────────────────┐
│ Import title   [In Review]                     [Publish]   [⋯]       │
│ Wiki  Activity                             3 spots · 1 blocks        │
├──────────┬──────────────────────────────┬─┬──────────────────────────┤
│ Contents │  Rendered wiki page          │┃│ Source PDF      12 of 180│
│ tree     │                              │┃│ ┌──────────────────────┐ │
│  • page  │                              │┃│ │ page 11              │ │
│  • page● │                              │┃│ └──────────────────────┘ │
│          │  ┌────────────────────────┐  │┃│ ┏━━━━━━━━━━━━━━━━━━━━━━┓ │
│          │  │ Review tray            │  │┃│ ┃ page 12  Needs review┃ │
│          │  └────────────────────────┘  │┃│ ┗━━━━━━━━━━━━━━━━━━━━━━┛ │
└──────────┴──────────────────────────────┴─┴──────────────────────────┘
```

Three parts:

| Part | Content |
|---|---|
| Wiki pane | The contents tree (collapsible) and the rendered wiki page. |
| Divider | Drag to resize. Double-click resets to the default width. |
| PDF pane | Every page of the source PDF in one vertical scroll. Collapsible. |

The review tray floats over the wiki pane (section 4).

The tray header carries the counts ("Review" with a count, or "All reviewed"), so the tab bar
stays plain.

## 2. Wiki pane

### Contents tree

- The `Wiki Document` tree from `wiki.api.wiki_space.get_wiki_tree`, as the 0.8 Wiki
  tab shows it.
- A badge shows the number of open spots on a page. Red when one of them blocks
  publishing, else amber. Its tooltip and the row's accessible name say it in words
  ("3 open spots, 1 blocking"). A closed group also counts the pages it hides. Only while
  the import is `In Review`.
- Every group opens and closes with its chevron, and starts open. **Collapse all** and
  **Expand all** sit next to the filter. A click on a group's row opens its page, and
  opens the group too. The closed groups are kept while the workspace is on screen.
- **Filter pages** keeps the pages whose title has the text, the groups above them, and
  everything inside a group that matches. Case and accents do not matter. Escape clears
  it. Without a match it says so and offers **Clear filter**.
- Opening a page or a spot opens the closed groups above its row, clears a filter that
  hides it, and scrolls the row clear of the tray. A hovered spot marks its row only when
  the row is already visible, so sweeping the list does not move the tree.
- The tree follows the WAI-ARIA tree pattern (`tree`, `treeitem`, level, position,
  expanded, selected). It is one tab stop, on the last focused row, else the open page.
  Up, Down, Home and End move the focus, Right opens a group or goes into it, Left closes
  it or goes to its parent, and Enter or Space opens the page.
- A title takes up to two lines. The first three levels indent by 12 px and deeper ones by
  6 px, up to 60 px.
- A wiki without pages shows "This wiki has no pages".
- `workspace/WikiTree.vue` is the component and `utils/wikiTree.js` its logic. frappe-ui's
  `Tree` is not used, because Enter only toggles there and a row cannot be marked as the
  open page.
- The tree is 220 px wide, under its own 40 px header: the space title, then a
  **Hide tree** icon (tooltip "Hide tree (Ctrl \\)"). In a wiki that several documents
  share, the header stands for this document's top group and the group is not listed.
- Hidden, the tree leaves a 44 px rail with a **Show tree** icon, level with the hide
  icon. Ctrl+\\ (Cmd+\\ on a Mac) toggles it, but not while typing in a field. The
  state is saved per browser in `wikify.workspace.tree`.
- There is no full-width toolbar over the tree and the page.
- The selected page is in the route as `?page=<wiki document>`.

### Changing the wiki by hand

A Wikify Manager can rename, move and edit pages while the import is `In Review`. A Wikify
User and a published wiki show none of these actions, and the server refuses them. After
publishing, pages are edited in the Wiki app, through **Open in Wiki**. No AI runs here.

- **Menu.** Each row ends in a menu: **Edit text**, **Rename**, **Move up**, **Move down**
  and **Move to…**. It shows on hover and focus, and always on touch screens. Tab goes from
  the focused row to its menu. A group has no **Edit text**, because the live wiki opens a
  group on its first page. Its own text is on its "Overview" page.
- **Rename** keeps the page's address, so links to it keep working. Links that show the old
  title, such as those on Contents, get the new one.
- **Move up** and **Move down** stay inside the group. Alt+Up and Alt+Down on a row do the
  same. **Move to…** asks for a group, or the top level, and puts the page at its end.
- **Drag** a row with a mouse or pen. A blue line shows the new place, and a ring marks the
  group it goes into. Under the last page of a group, the pointer's sideways distance picks
  the level. A closed group opens after 600 ms, the tree scrolls near its edges, and Escape
  cancels. Touch screens scroll instead, and use the menu.
- A filter hides the pages between two rows, so it turns off dragging, **Move up** and
  **Move down**. **Move to…** still works.
- A page cannot move into itself or its own pages. The "Overview" page of a group cannot
  leave its group, for the assistant too, because it is found by its place. Its **Move to…**
  is off, and a drag shows no place outside the group.
- A move shows at once. When the server refuses it, the tree goes back and a toast says why.
  A drag and **Move to…** offer **Undo** in their toast.
- Contents keeps the order of the PDF after a move. Its links still work.
- **Edit text** swaps the page for its Markdown, with **Save** (Ctrl+S) and **Cancel**
  (Escape). Leaving with unsaved text asks "Discard your changes?": on another page, tab or
  route, on **Publish**, and in the browser's own words when the tab closes. The review tray
  hides until then, because the text cursor could go behind it.
- `wikify.api.page_edits.save` takes the fingerprint of the text that was opened. When the
  page changed since, it saves nothing, and the editor offers **Keep my text** and **Load new
  version**. A change made in this workspace, by the assistant or on a spot, shows that at once.
- Each change adds a row to **Done** ("Changed by hand") and to the activity timeline. A text
  edit can be undone from **Done**.
- Tags and spots belong to the PDF section behind a page, so they follow it. A spot keeps the
  section's title from the PDF after a rename.
- `wikify/api/page_edits.py` is the API. It shares its checks and its move with the
  assistant's tools. `composables/useWikiEdits.js`, `composables/useTreeDrag.js` and
  `utils/treeMoves.js` hold the client side.

### Page

- Rendered by `wikify.api.wiki.render_wiki_page`, as today.
- The header shows the page title, **Edit text** and a link that opens the page in the
  Wiki app.
- The page shows no status note. The header badge shows `In Review` or `Published`.
- A sticky 40 px row at the top of the article holds **Show PDF** while the PDF is
  closed, and **All pages** on a narrow screen. Without it the article starts with its
  usual top padding.
- The article has bottom padding equal to the tray height plus 24 px, so the last line
  can scroll above the tray.

### Following the PDF

Selecting a wiki page scrolls the PDF pane to the page's `page_start`. The PDF pane does
not drive the wiki: scrolling the PDF never changes the wiki page.

## 3. PDF pane

### Header

- "Source PDF", the file name as a link that opens the PDF in a new tab.
- The current page as "12 of 180". Clicking the number turns it into an input. Enter
  jumps to the page. A number outside the document keeps the input open, with "Enter a page
  from 1 to 180" under it. Escape closes it.
- Previous and next page buttons.
- A collapse button. When the pane is collapsed, the top of the article shows
  **Show PDF**.

### Pages

- Every `Source Page.image` in `page_no` order, in one vertical scroll, 16 px apart.
- Each page has its own shape, from `Source Page.image_width` and `image_height`, which the
  parse stores. A page without them takes the shape of the first page that has them, then
  its real shape once its image loads.
- Only the pages in view and one screen above and below them are rendered, so a 400-page
  PDF loads a handful of images in every browser. While the user drags the scrollbar past
  many pages, images wait until the scroll slows down.
- The current page is the page with the largest visible area, and the header updates as the
  user scrolls. A page that a button, a link or the wiki turned to stays current until the
  user scrolls away, even when a page under it shows a larger area.
- A page with no image shows a gray box with "No image for page N". An image that fails to
  load shows "Could not load page N." and **Try again**.
- When the list of pages fails to load, the pane shows "Could not load the PDF pages" and
  **Try again**. "No pages yet." is only for a document without pages.

### Zoom and page text

A small bar floats over the bottom of the pane.

- **Zoom out**, **Zoom in** and **Fit width**. 100% is the width of the pane, and every page
  has that width. The levels go from 50% to 400%. Zooming keeps the page, or the place in
  the middle of the view after the user scrolled.
- **Show page text** puts the text Wikify read from each page in place of its image, to
  select, copy, or hear in a screen reader. `wikify.api.wiki.get_source_page_text` returns
  one page as HTML, and the pane asks only for the pages it renders. It checks read access
  on the page. A page of a hidden project gives the same error as a missing page.

### Flagged pages

A page is flagged when an open spot lists it in `issue.pages`, and only while the import
is `In Review`. Once it is published nobody can act on a spot here, so the PDF stays plain.

| Severity | Outline | Badge |
|---|---|---|
| `blocks` | 2 px red | "Blocks publishing" |
| `review` | 2 px amber | "Needs review" |

Clicking the badge selects a spot in the tray (section 4): the spot about that exact
page if there is one, else the first open spot that covers the page.

When a spot is previewed or selected, the PDF scrolls to its first page and draws its
`regions` as outlined boxes, each with its label ("Table" or "Figure") on it. When a region
is below the fold, or beside the view of a zoomed page, the PDF scrolls on until it shows.

### Resize and collapse

- The divider is a 5 px handle with `role="separator"` and `aria-orientation="vertical"`.
  Pointer drag resizes. Left and Right arrow keys move it by 2%.
- The wiki pane stays between 35% and 75% of the workspace.
- The width and the open state are saved in `localStorage` under
  `wikify.workspace.pdf`. Reads and writes are wrapped so a blocked storage falls back
  to the defaults.

## 4. Review tray

The tray docks 24 px above the bottom of the wiki pane, centered, up to 576 px wide
(`w-[36rem]`). It has a border, `shadow-xl` and `rounded-6`, on `bg-surface-base`. It
shows one view at a time: the list, a spot, or Done. On a narrow screen it is a sheet on
the bottom edge (section 7).

### List view

```
┌──────────────────────────────────────────────────────────┐
│ ⠿ Review (3)                                 ✦  ⟲  ⌄ │
├━━━━━━━━━━━━━━━━━━━━━━━───────────────────────────────────┤
│ [All 3] ● Blockers 1   Tables 1   Text 1   Document 1    │
├──────────────────────────────────────────────────────────┤
│ ● Table lost its separator row                ✦   p. 12  │
│ ● Page could not be read                      ✦   p. 19  │
│ ● Sections have no type yet                    Document  │
└──────────────────────────────────────────────────────────┘
```

- **Header:** a grip, "Review" with the open spot count in a gray badge and, when there
  are any and no filter shows them, the blocker count in red. A user who may only read
  sees a "Read only" badge.
  On the right: a wand icon for Auto-fix (tooltip "Auto-fix", or "Fixing X of Y" with a
  spinner while it runs), a history icon that opens Done (tooltip "Done"), and
  collapse.
- **Progress:** a 2 px green bar on the header's bottom edge fills with done spots out
  of all spots. It is a `progressbar` labelled "X of Y done", which is also its tooltip.
- **Filters:** one chip per kind of spot, each with its count: All, Blockers, then the
  types (Text, Tables, Pictures, Formatting, Document) from the spot's `category`. One chip
  is on at a time. A chip that would show no spot or every spot is left out, so a queue
  whose spots are all alike has no chips. When the last spot of a filter is fixed, or a
  link opens a spot that the filter hides, the filter goes back to All.
- **List:** one row per spot, in the 0.8 sort order: the severity dot, the title,
  a wand when Auto-fix fixes the spot (from the listed spot's `fixable` flag), and the
  page. A row is at least 36 px high, and 44 px on a touch screen. A long title wraps, so
  it is never cut. The list scrolls past about 6 rows.
- **All reviewed:** with no open spot, the tray shrinks to a one-line pill: a grip, a
  green check, "All reviewed", "Publish when ready" (hidden below `sm`) and the history
  icon. It grows back when a spot opens again.

### Spot view

Selecting a spot replaces the list.

```
┌──────────────────────────────────────────────────────────┐
│ ← All spots                                  2 of 3  ‹ › │
├──────────────────────────────────────────────────────────┤
│ ● Needs review · Gluconeogenesis · p. 19                 │
│ We could not get a good read of this page                │
│ The call to the vision model failed, so ...              │
│ ◉ Re-read the page with the vision model      Suggested │
│ ○ Add the page as an image                               │
│ ✦ Ask assistant            [Mark as fine] [Apply fix ⌘↵] │
└──────────────────────────────────────────────────────────┘
```

- **Header:** **All spots** goes back to the list. "N of M" with previous and next
  buttons steps through the spots of the filter. With a filter on, the back button carries
  the name of the filter.
- **Body:** the severity as a colored dot and text, the same dot as the list row (red
  "Blocks publishing" or amber "Needs review"), then the section and page, the title
  and the reason.
- **Fixes:** a frappe-ui `RadioGroup`, so the fixes are one tab stop and the arrow keys
  pick one. The picked fix shows what it does and what it costs. With a single fix, the
  row shows a wand instead of a radio and no **Suggested** badge. An `on_request` fix
  shows a field for the re-read instruction below the fixes.
- **Cost:** `get_issue` returns `ai` with each fix: the PDF pages that AI reads, and the
  expected cost and seconds, or null when unknown. A fix that makes no AI call says that
  it is free.
- **Scores** are out of 100: the score of the fix and of the version in use.
- **Warning:** a fix that replaces earlier edits to the page says so on its own line.
- **Size:** the list, a spot and Done have one height, so the buttons in the header stay in
  place. A spot grows only when its content needs more room.
- **Apply fix** that cannot run says why above the footer: there is no ready fix.
- **Read only:** a user who may not change the spot sees a banner instead of the actions.
- **Load error:** the message and **Try again**. A spot that is gone has no such button.
- **Footer:** **Ask assistant** opens the assistant panel with a new chat. The context
  chips hold the spot's page, and the prompt starts with the spot's title and reason.
  **Mark as fine** and **Apply fix**, which is the only solid button. While the page has to
  be read first, **Re-read page** takes its place. A
  settled spot shows its outcome and **Reopen** instead.

### Done view

The history icon opens the settled spots, newest first, under a back arrow, "Done"
and the count. One row each: a muted check, the title (a button when
the spot still exists), the outcome (hidden below `sm`), a short age ("2h", "1d") and
**Undo** where 0.8 allows it. **Undo** shows on row hover or
focus, and always on touch screens. A spot that changed after the review shows an
amber warning icon with the tooltip "Changed since you reviewed it".

### Moving the tray

- The header rows are the drag handle, marked by a grip on the left. Buttons and the
  header text (`data-no-drag`) keep their own cursor and do not start a drag.
- The grip is a button. With the focus on it, the arrow keys move the tray by 24 px, or by
  120 px with Shift, and Home docks it.
- The tray stays 8 px inside the wiki pane, also when it changes height or the window
  resizes.
- Double-click the grip or the empty header space to dock the tray again.
- The offset from the dock is saved per browser in `wikify.workspace.tray`.

### Preview and select

| Input | Result |
|---|---|
| Pointer rests on a row for 300 ms | Preview the spot (section 5). |
| A row gets focus | Nothing changes behind the tray. |
| Pointer leaves the tray, nothing selected | The wiki page and PDF return to where they were. |
| Click a row, or Enter on a focused row | Select the spot. The preview stays. The route gets `?spot=<issue id>`. |
| Escape | Clear the selection and the preview. In Done, go back to the list. |
| Arrow Up and Arrow Down | Move focus between rows. |
| Cmd or Ctrl + Enter | Apply the selected fix. |

Only a mouse or a pen previews by hover, and only when it moves: a list that scrolls under
a still pointer does nothing. The wait keeps the pages still while the pointer crosses the
list. Focus never swaps the pages, because a keyboard or screen reader user has to pass
over rows to reach one, and cannot see or did not ask for the change behind the tray.
Enter opens the spot, and that swaps the pages.

A live region says which spot is open ("Spot 2 of 5. Blocks publishing. ..."), which filter
is on, and that the tray is docked again. When a view goes away with the focused control in
it, the focus moves to the open spot, or back to the row that opened it.

### Actions

All actions call the 0.8 APIs in `wikify.api.review`. None of their behavior changes.

| Action | API | After |
|---|---|---|
| **Apply fix** | `apply` | Toast "Fixed on the wiki" with **Undo**. The next open spot is selected. |
| **Mark as fine** | `accept` | The next open spot is selected. |
| Fix radio rows | `issue.suggestions` | Picking a row makes it the fix that **Apply fix** runs and previews it. |
| **Ask assistant** | `askAgent` | Opens the assistant panel. The assistant edits the page itself, and its edit shows in Done with **Undo**. |
| **Re-read page** (spots with an `on_request` suggestion) | `preview_reparse` | Same as the assistant: spinner, then the new reading is the fix to preview. |
| **Auto-fix** | `fix_all` | A wand icon, shown when any spot is fixable. No count on screen: the row wands show which spots it fixes. Its accessible name ("Auto-fix 2 spots") carries the count. The question comes from `get_auto_fix_plan`: every spot with its fix, which fixes use AI, how many PDF pages AI reads, and about what that costs and how long it takes. When AI work is stopped, it says so. Auto-fix covers all spots, also with a filter on. Then progress in the tray header. |
| **Undo** | `undo` | In the toast and in the Done view. |

When the import is not `In Review`, the tray is hidden (D7).

## 5. Live preview

### What the user sees

1. The wiki pane shows the spot's wiki page with the fix applied, under a blue
   **Preview** badge: "Not applied yet. Green is added, struck red is removed." It does
   not change the route, so leaving the preview returns to the page and scroll position
   the user had.
2. Changed blocks are marked:

   | Change | Style |
   |---|---|
   | Added block | `bg-surface-green-2`, a 2 px green left rule |
   | Removed block | `bg-surface-red-1`, struck through, `text-ink-gray-5`, a 2 px red left rule |

   A changed block shows as its old version, removed, above its new version, added, so
   nothing the fix drops goes unseen. A block whose only change is spacing is not marked.
3. The first marked block scrolls to the top of the pane, above the tray.
4. The PDF pane scrolls to the top of the spot's `first_page`, even when that page is
   already the current one. Selecting the spot also outlines its regions. `first_page`
   is the first of the spot's `pages`; a document spot sets it itself: the first failed
   page for `doc_vision_failed`, the first untyped section's page for
   `doc_unclassified`. Document spots still flag no pages.

A spot with no `wiki_document` (a document spot such as `doc_vision_failed`), and a fix
that needs a model call (`on_request`), cannot preview. The wiki pane stays on the page
it shows. For a re-read, the footer offers **Re-read page**; once the new reading is in,
"Use the new reading" previews like any other fix.

### API: `wikify.api.review.preview_fix`

```python
@frappe.whitelist()
def preview_fix(import_name: str, issue_id: str, suggestion: str = "") -> dict
```

- Read permission on the import. No write. No decision. No log line.
- With no `suggestion`, previews the recommended fix. That is what a hover asks for.
- Finds the suggestion as `apply` does. If it has no `make`, or the spot has no wiki
  page, returns `{"previewable": False}`.
- Returns:

  ```python
  {
      "previewable": True,
      "suggestion": "...",    # the fix shown, so a hover and a selection share a cache entry
      "wiki_document": "...",
      "title": "...",
      "html": "...",          # the page rendered with the change blocks wrapped
  }
  ```

- The diff is by block. `engine/review/preview.py` splits the before and after markdown
  on blank lines, keeping a fenced code block whole, and compares the blocks with
  `difflib.SequenceMatcher`, ignoring spacing. Marked blocks are wrapped in
  `<div class="wikify-change" data-change="added|removed">` with blank lines inside, so
  markdown-it still parses them as markdown. A wrapped block with an unclosed fence gets
  the fence closed, so it cannot swallow the closing `</div>`. The whole page is then
  rendered once with the Wiki app's `render_markdown`, so tables, callouts and mermaid
  render as they do on the real page.
- The frontend (`composables/useFixPreview.js`) keeps the last 20 previews in memory,
  keyed by issue and suggestion. Any reload of the review data, which follows every
  apply, undo, Fix all step and assistant edit, empties the cache and refetches the
  preview on screen.

**Apply fix** sends the issue's 0.8 `fingerprint`, so `apply` refuses if the page changed
after the spot was opened.

## 6. Other states

| Status | Wiki pane | PDF pane | Tray |
|---|---|---|---|
| `Processing` | The 0.8 step list with the percentage, the running time and about how long is left, centered. In the queue: the jobs ahead of it and an estimate | Pages appear as `Source Page` rows exist | Hidden |
| `In Review` | As above | As above | Shown |
| `Published` | The wiki, no spot counts and no edits | Pages, no flags | Hidden |
| `Failed` | The 0.8 red Alert, gray after a cancel. It says how many pages are kept and what the rest will cost | As above if pages exist | Hidden |

## 7. Narrow screens (under 1024 px)

The workspace uses the app's narrow breakpoint (`useIsNarrow`), where the desktop
sidebar leaves no room for a split.


- The contents tree becomes a dropdown in the wiki pane header.
- The PDF pane is collapsed. **Show PDF** opens it as a full-height sheet over the
  wiki, with a close button. It opens at the current spot's page.
- The tray is a sheet on the bottom edge, full width, with its list capped at 40% of the
  screen height and a spot at 50%. It cannot be moved and has no grip. A spot can be
  collapsed to its header, to see the page behind it. The place that the tray had on a wide
  screen is kept.
- There is no hover. A tap selects a spot, which previews it.
- No horizontal scroll at 390 px.

## 8. Routes

| Old | New |
|---|---|
| `/import/:name/overview` | `/import/:name/wiki` |
| `/import/:name/overview?spot=<id>` | `/import/:name/wiki?spot=<id>` |
| `/import/:name/wiki?page=<doc>` | unchanged |
| `/import/:name/logs` | unchanged |

`?spot=` selects the spot and opens its wiki page. If both `spot` and `page` are set,
`spot` wins.

## 9. Removed

- `components/review/OverviewTab.vue`, `ReviewDashboard.vue`, `ReviewItem.vue`,
  `SuggestionCard.vue`, `RereadPanel.vue`, `DiffView.vue`, and `WikiTab.vue`.
- The page-number strip and the single-page view in `PdfPane.vue`.
- The Overview tab.

## 10. Tests

### Backend

- `preview_fix` returns the same content that `apply` would write, for every
  suggestion with `make`.
- `preview_fix` writes nothing: no `Wiki Document` change, no `Wikify Review Decision`,
  no log line.
- `preview_fix` returns `previewable: False` for `on_request` suggestions and document
  spots.
- The block diff marks an added, a removed and a changed block, and leaves a fenced
  code block with a blank line inside it whole.
- A page moves, gets a new title and new text, and keeps its address, tags and spots. A move
  into itself, a stale edit, a published wiki, a Wikify User and a hidden project are refused.

### Frontend (Playwright)

- The PDF pane scrolls through all pages. The header page number follows the scroll.
- A flagged page has the outline and badge. Clicking the badge selects its spot.
- A 300-page PDF with mixed page sizes renders and loads only the pages near the view, and
  the page asked for is at the top at each zoom level.
- The tree has one tab stop, closes and opens groups by keyboard, filters with the parents
  kept, and reveals the page of an opened spot.
- A page is renamed from its menu, moved by keyboard, **Move to…** and drag, and edited.
  A refused move puts the tree back. Unsaved text and a newer version are never lost silently.
- Dragging the divider resizes the panes. Collapse and reload keep the PDF collapsed.
- Hovering a spot shows the highlighted change on the wiki and scrolls the PDF to the
  page. Leaving the tray restores the page.
- Clicking a spot, then **Apply fix**, writes the wiki, shows the Undo toast and
  selects the next spot. Undo restores the page.
- `/import/<name>/overview?spot=<id>` lands on the workspace with the spot selected.
- A selected spot replaces the list, and previous and next step through the queue.
- The tray drags by its header, stays inside the wiki pane, keeps its place after a
  reload and docks again on double-click. The arrow keys and Home do the same.
- A filter narrows the list and the paging. Focus on a row swaps nothing.
- The Auto-fix question lists its spots and the cost. A spot that fails to load offers
  Try again.
- At 390 px: no horizontal scroll, the tray docks to the bottom, the PDF opens as a
  sheet.

# 0.8: Wiki First

> This is the behavior spec. The delivery order is in
> [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md) (slices 36 to 40).

## 1. Statuses

`Wikify Import.status` becomes:

| Status | Meaning | Badge |
|---|---|---|
| `Processing` | A parse, remediation or wiki build job runs. `stage_label` says which. | gray |
| `In Review` | The draft wiki exists and is not published. | orange |
| `Published` | The Wiki Space and its pages are published. | green |
| `Failed` | The last job failed or was cancelled before a draft wiki existed. | red, or gray with the text **Cancelled** |

Three fields carry the detail that the old statuses carried:

| Field | Holds |
|---|---|
| `stage_key` | The step that runs: `read`, `improve`, `sections`, `tags` or `build`, or `cancelled` after a cancel. The screen maps steps with it. Without a key it knows, it shows the label and no step, percentage or time. |
| `stage_label` | Free text for people, such as `Improving page 12 of 40`. No code reads it. |
| `stage_progress` | One percentage over all steps, so it never goes back. The shares are in `jobs/progress.py`. The progress bar on the card reads it too. |

`expected_end` is about when the import ends. It starts from the time that past documents took, and
trusts the speed of the current run more as more of it is done. Without past documents it stays empty
until a part of the pages is improved.

A job that fails or is stopped **after** the draft wiki exists leaves the import in
`In Review` and writes the error to Logs. The user keeps a working draft.

### Cancel

**Cancel import** in the header stops a queued or running import, after a confirm. It needs write
access.

- It clears the `Import Run`, so the job cannot save any more and stops at its next page. The job is
  not killed, because some Frappe workers run their jobs in the web process. The pages that it reads
  at that moment are paid for and lost.
- A job that waits in the queue is removed from it.
- The import keeps the status `Failed`, so Retry, delete and the stalled check treat it as before.
  `stage_key = cancelled` tells the two apart. The screen shows **Cancelled** and **Continue**.
- A cancel and a job that ends at the same moment lock the same row. If the job is first, the import
  is `In Review` and the cancel is refused.
- **Continue** and delete are refused while the cancelled job still waits for its open pages.

### Migration (patch `v1_2/wiki_first_statuses`)

| Old status | New status | Extra work |
|---|---|---|
| `Draft`, `Queued`, `Parsing`, `Remediating`, `Generating Wiki` | `Processing` if a job for the import is still queued or running, else `Failed` | none |
| `Review`, `Tree Review`, `Graphed` | `In Review` | Build the draft wiki (section 2) if `wiki_space` is empty. |
| `Stopped` | `In Review` if `wiki_space` is set, else `Failed` | none |
| `Completed` | `Published` | none |
| `Failed` | `Failed` | none |

The patch is idempotent. It enqueues the draft wiki builds on the `long` queue so
`migrate` does not wait on them.

## 2. Parsing ends in a draft wiki

The parse job (`jobs/parse.py`) keeps every stage it runs today: parse, remediate,
sectionize, classify. Then it adds one stage, **Building wiki**, which calls
`engine.generate.generate_wiki`. The generator now always writes a draft:

- The job creates a new Wiki Space for the import with `is_published = 0`. The space
  title is the import title. The route is the slugified title, with a numeric suffix
  if the route is taken.
- Every `Wiki Document` it writes has `is_published = 0`.
- `Wikify Import.wiki_space` is set at the end of the stage.

When the stage finishes, the job sets `status = In Review`.

After this point **no code path calls `generate_wiki` for the import again**. The
`regenerate_wiki` agent tool, the Generate button and the wiki space picker are
removed. A user who wants a clean start deletes the import and imports the PDF again.

## 3. Who owns the content

| Row | Before the draft wiki | After the draft wiki |
|---|---|---|
| `Source Page` | Written by parse and remediation | Read-only. Holds the page image, scores and parse candidates. |
| `Source Section` | Written by sectionize and classify | Read-only. Keeps `wiki_document`, `page_start`, `page_end` and `section_type` as the map from PDF pages to wiki pages. |
| `Wiki Document` | n/a | **The content.** Every fix writes `content`, `title` or the tree here. |

`assert_not_published` becomes `assert_in_review`: content writes are allowed only while
the import is `In Review`.

### Agent tools

| Tool today | 0.8 |
|---|---|
| `edit_section_content`, `edit_page_content` | Replaced by `edit_wiki_page(wiki_document, old, new)`. Same find and replace contract as `_apply_edit`. |
| `rebuild_section_from_pages`, `sync_wiki_page` | Replaced by `rewrite_wiki_page_from_pdf(wiki_document, instruction)`. It reparses the pages the section covers with the vision model and writes the result to the wiki page, not to `Source Page`. |
| `move_section`, `rename_section`, `create_section`, `delete_section`, `split_section`, `merge_sections`, `toggle_include_in_wiki` | Replaced by the same verbs on `Wiki Document` (`move_wiki_page`, `rename_wiki_page`, and so on). They use the Wiki app's own tree API so `lft`, `rgt` and routes stay valid. |
| `set_section_type`, `reclassify` | Kept. The type is metadata on `Source Section`, and the Wiki tab shows it next to the page. |
| `regenerate_wiki` | Removed. |

Every write tool records a `Wikify Review Decision` row with `content_before` and
`content_after` (section 5), whether it came from a fix button or from chat.

## 4. Issues point at wiki pages

The 0.7 issue dict and the detection rules in `engine/review/rules.py` stay. Three
things change.

**1. The target names a wiki page.** `target` gains `wiki_document` and
`wiki_title`:

- A section issue uses `Source Section.wiki_document`.
- A page issue uses the section whose `page_start..page_end` holds the page. If more
  than one section covers the page, it uses the first one. The item screen lists the
  others as "Also on".
- A document issue has no `wiki_document`.

**2. Lint runs on the wiki.** `section_lint` reads `Wiki Document.content`, not
`Source Section.markdown`. When an edit removes the broken markup, the issue
disappears on the next read, as in 0.7.

**3. Page signals close by decision.** A page score never changes after the wiki is
edited, so a page issue closes only when a decision exists for its id
(`applied` or `accepted`). The `fingerprint` is now `sha1(Wiki Document.content)[:12]`.
If the wiki page changes after the decision, the item shows "Changed since you
reviewed it" in the Done list but does not reopen.

The severities stay: `blocks` means the page would render broken or lose content on
the wiki, `review` means a person should look.

## 5. Fixing a spot

The item screen shows the issue, the diff and the PDF page.

### Apply fix

1. For a suggestion that needs no model (`use_candidate`, `page_image`, the lint
   fixes), the API computes the new wiki content straight away and returns the diff.
2. For a suggestion that needs a model (`reparse_page`, `ask_agent`), the user clicks
   **Preview**. A job runs and streams the diff back over realtime. Nothing is written.
3. The user clicks **Apply fix**. The API writes `Wiki Document.content`, stores a
   `Wikify Review Decision` (`action = applied`, `content_before`, `content_after`),
   adds a log line, and shows a toast "Fixed on the wiki".

`Wikify Review Decision` gains `wiki_document`, `content_before` (Long Text) and
`content_after` (Long Text).

### Undo

A Done item with an `applied` decision shows **Undo**. Undo writes `content_before`
back if the page still holds `content_after`. If the page changed since, Undo is
disabled with the note "This page changed after the fix."

### Mark as fine

Records `action = accepted`. No content changes. Same as 0.7 `accept`.

### Ask the assistant

A text box under the diff: "Tell the assistant what to change". It sends the
instruction, the issue and the wiki page to the agent with only the wiki edit tools.
The agent's edit comes back as a preview, and the user applies it the same way.

### Fix all

A button on the queue: **Fix all (N)**, where N counts open spots that have a
recommended suggestion. It opens a confirm that names N and says model fixes will run.
A job applies each recommended fix in order, records a decision per spot, and streams
progress to the queue. A spot whose fix fails stays open with the error in Logs. No
preview step: the confirm and the per-spot Undo cover it.

## 6. Overview tab

Route key `overview`. It is the first tab and the default.

**While `Processing`:** the step list (Parsing, Improving pages, Sorting sections,
Building wiki) with the current one active, and the progress bar.

**While `In Review`:** a two-pane layout.

- Left: the queue. KPI row (Pages, Needs review, Blocks publish), **Fix all**, and
  Open and Done lists grouped by category. Clicking a spot opens it in place at
  `?spot=<issue id>`. Back returns to the list.
- Right, 42% wide: the PDF pane. One page at a time with previous and next buttons and
  a page strip. Opening a spot jumps to its page and highlights the region when the
  issue has one.

**While `Published`:** the queue is read-only. Buttons are hidden and a note says
"Published. Edit pages in the Wiki app."

**On mobile:** the PDF pane moves under the item screen and is collapsed by default.

## 7. Wiki tab

Route key `wiki`. It shows the import's Wiki Space.

- Left: the `Wiki Document` tree. A dot marks pages with open spots.
- Right: the rendered page, the section type badge, and a link that opens the page in
  the Wiki app.
- While `In Review`, an Alert says "Unpublished draft. Readers cannot see this wiki
  yet."

## 8. Logs tab

Route key `logs`. The current Logs content, plus one line per applied, undone and
accepted spot.

## 9. Publish

The header has one solid button.

| Status | Button | Action |
|---|---|---|
| `Processing` | **Cancel import** (not solid) | Confirm, then stop. |
| `In Review` | **Publish** | Confirm, then publish. |
| `Published` | **Open wiki** | Opens the Wiki Space. |
| `Failed` | **Retry**, or **Continue** after a cancel | Goes on from the finished pages. It repeats the last steps, and the pages that the AI could not improve. |

The confirm:

- No blocking spots: title "Publish the wiki?", message "Readers will see this wiki.
  After publishing, edits happen in the Wiki app.", button **Publish**.
- With blocking spots: title "Publish with N spots still blocking?", message "N spots
  would render broken or lose content on the wiki. Readers will see them as they are.",
  red button **Publish anyway**.

`api.imports.publish(import_name)` sets `is_published = 1` on the Wiki Space and on
every `Wiki Document` in it, sets `status = Published`, and logs it. It runs in one
transaction.

## 10. Routes

| Old | New |
|---|---|
| `/import/:name/review` | `/import/:name/overview` |
| `/import/:name/pdf`, `/import/:name/pages` | `/import/:name/overview` |
| `/import/:name/tree`, `/import/:name/wiki` | `/import/:name/wiki` |
| `/import/:name/overview` (was Logs) | `/import/:name/overview` (now Overview) |
| none | `/import/:name/logs` |

`?item=` becomes `?spot=`. The router keeps `?item=` as an alias for one release.

## 11. Removed

- Frontend: `PageReview.vue`, the PDF tab, the Pages tab, `SectionTree.vue` drag
  editing, `WikiPublish.vue` and its space picker.
- Backend: `api.imports.trigger_remediation`, `api.imports.reclassify` (the agent tool
  stays), `api.review.apply_safe`, the `page_map` endpoint, the Generate Wiki API, and
  the statuses listed in section 1.
- Agent: `regenerate_wiki`, `sync_wiki_page`, and the section content tools.

## 12. Tests

- Parse job on a small fixture PDF ends in `In Review` with an unpublished Wiki Space
  and unpublished pages.
- Applying each no-model suggestion writes `Wiki Document.content`, records
  `content_before` and `content_after`, and leaves `Source Page` and `Source Section`
  unchanged.
- Undo restores the content. Undo refuses when the page changed after the fix.
- A lint issue disappears after an edit fixes the markup. A page issue closes only by
  decision.
- Fix all applies only recommended fixes and records one decision per spot.
- Publish sets every page and the space to published, and works with blocking spots
  open.
- Content writes are refused when the import is `Published`.
- The migration patch maps every old status and is idempotent.

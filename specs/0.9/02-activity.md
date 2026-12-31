# 0.9: Activity Tab

The Logs tab becomes **Activity**. It tells the reader what Wikify did to their PDF in
plain words. The raw log lines stay one click away for debugging.

Prototype: https://sketch.netchamp.dev/u/gajjug004/wikify-import-activity (layout
**Stages**).

## 1. Tab

- The tabs are **Wiki** and **Activity**. `/import/<name>/logs` redirects to
  `/import/<name>/activity`.
- The red `imp.error` box is removed. The failed step shows the error instead.

## 2. Number strip

Six items, each a label and a value (`text-2xl font-semibold tabular-nums`), in
`grid-cols-2 sm:grid-cols-3 lg:grid-cols-6` with `lg:divide-x`.

| Label | Value |
|---|---|
| Reading quality | `canonical_mean ?? mean_score` as a percentage. Stored as 0 to 1. |
| Pages | `page_count` |
| Sections | Count of Source Sections |
| Processing time | `completed_at - started_at`: "51 min", "1 h 4 min". The tooltip reads "2 Dec, 11:30 to 12:21". While processing, the label is "Running for" and the value ticks. |
| Open spots | `get_review.summary.open` |
| AI cost | `$1.84`, or "—" when not tracked |

## 3. Log events

Every `log()` call stores a stable `event` in the entry's `details` (JSON). `details`
replaces the old `meta` field: that name clashed with `Document.meta`, so the field
never stored anything. Jobs also store a `run` id: `log()` reads it from
`frappe.flags.wikify_run`, which each job sets when it starts. The message text stays
as it was, for the raw log.

| Event | Where | Meta |
|---|---|---|
| `parse.start` | parse job | |
| `parse.context` | parse and classify jobs | |
| `parse.page` | parse job, per page | `page_no`, `total`, `kind`, `composite` |
| `remediate.start` | parse job | `pages` |
| `remediate.page` | parse job, per page | `page_no`, `total`, `adopted`, `before`, `after`, `vision_failed`, `cost` |
| `remediate.skipped` | parse job, no model key | |
| `sections.done` | engine tail of the parse job | `sections`, `top_level` |
| `classify.start` | classify job | |
| `classify.section` | engine tail and classify job, per section | `title`, `section_type`, `done`, `total` |
| `classify.done` | engine tail and classify job | `sections`, `by_type` |
| `remediate.done` | parse job | `adopted`, `targets`, `cost` |
| `parse.done` | parse job | `pages`, `sections`, `mean` |
| `build.done` | parse and generate jobs | `pages`, `groups`, `links`, `space` |
| `import.retry` | retry API | |
| `import.cancel` | cancel API. It makes its own run, "Cancelled the import" | |
| `import.error`, `classify.error`, `build.error` | job failures and the stalled-job check | `error` (the exception message) |
| `review.fixed`, `review.fine`, `review.undo` | review API and Fix all | `issue_id`, `title`, `outcome` |
| `review.fix_all`, `review.fix_all_done`, `review.error` | Fix all job | `spots`, `fixed`, `issue_id`, `error` |
| `publish` | publish API | `pages` |
| `assistant` | assistant write tools | `wiki_document` |
| `wiki.edit` | nothing now; older logs have it for a change made by hand | `wiki_document` |

The engine stays free of DocType logging: `rebuild_and_classify` and `remediate_pdf` take
an `event_cb(event, meta)` that the job turns into log lines.

## 4. API

`wikify.api.activity.get_activity(import_name)` checks read permission on the import
and its project, then folds the entries on the server.

```
{
  "stats": {"quality", "pages", "sections", "cost", "started_at", "finished_at", "running"},
  "runs": [
    {"id", "kind", "title", "by", "when", "steps": [
      {"id", "icon", "title", "summary", "note", "error", "status",
       "start", "end", "progress": {"done", "total"}, "detail": {...}}
    ]}
  ]
}
```

- **Runs**, oldest first. Entries with a `run` id group by it. Entries without one group
  by kind while the kind stays the same: review actions make one "Reviewed spots" run,
  assistant edits make one "Assistant edit" run, older changes by hand make one "Edited the
  wiki" run per person, and each publish is a run.
  `import.error` without a run (the stalled-job check) joins the latest import run.
- **Run titles:** "Imported the PDF" ("Imported the PDF again" after the first),
  "Sorted sections again", "Built the wiki again", "Ran Auto-fix", "Reviewed spots",
  "Assistant edit", "Edited the wiki", "Published the wiki". `by` is "You" for the session user, otherwise
  the full name.
- **Step status:** `done`, `warn`, `error`, `running`, `pending`. In a running import,
  the active step is `running` with `progress`, and the later steps are `pending`.
- **Import steps:** "Read N pages" (detail: pages under 90% with kind and quality),
  "Improved N pages" (note when the vision pass failed on some pages; detail: before
  and after per adopted page, by gain), "Split into N sections", "Sorted sections into
  N types" (detail: counts by type and section to type), "Built the wiki".
- **Type names** come from the Section Type label, else the slug in sentence case.
  The response has no engine words or 0 to 1 scores.
- **Entries without `event`** (logged before 0.9) fold into one "Earlier activity" run
  with one plain step per stage that shows the last message.
- **Raw log:** `get_activity` also returns `raw`, the old lines, for the Raw log dialog.

## 5. Timeline

- Heading "Timeline" and a ghost **Raw log** button. The header ⋯ menu also has
  **Raw log**.
- Each step: a status circle on a vertical line, the title, an optional gray summary,
  an amber note, red error text, the duration on the right, and a chevron when it has
  details.
- A running step shows a `Progress` bar and "Page 64 of 180". The tab refetches on
  `wikify_import_log` and `wikify_import_progress`, at most every 2 seconds.
- A failed step shows the error, **Retry** (solid) and **Show details**, which opens
  the Raw log dialog. Admins and managers also see the traceback there.
- The Raw log dialog (`size="3xl"`) shows the exact lines, with **Copy** and
  **Download**.

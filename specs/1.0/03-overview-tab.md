# 1.0: Overview Tab

The import's Activity tab becomes **Overview** and opens first. It shows the number strip,
the import's categories and the activity timeline.

## 1. Tabs and routes

- The tabs on `ImportDetail` are **Overview** (key `overview`) and **Pages** (key
  `wiki`, as in 0.9). Overview is the default for a link without a tab.
- `/import/<name>/activity` and `/import/<name>/logs` redirect to `overview`.
- 0.9 redirected `overview` to `wiki`. That redirect now applies only when the link has a
  `spot` or `item` query, so old review links still open the spot in the Pages tab.
- Links that point at the draft wiki keep `tab: "wiki"`: the Pages tab, a spot, a page in
  the review tray, and the "Open page" action on an activity step.
- `ActivityTab.vue` is renamed `OverviewTab.vue`. The `components/activity/` folder keeps
  the timeline parts.

## 2. Layout

One column, `max-w-[940px]`, `space-y-10`, as the Activity tab is today:

1. **Number strip.** Unchanged from [`../0.9/02-activity.md`](../0.9/02-activity.md)
   section 2.
2. **Categories.** Section 3.
3. **Timeline.** Unchanged, with the new "Sorted into categories" step
   ([`02-categories.md`](02-categories.md) section 5).

## 3. Categories section

- Heading row: "Categories" (`text-base-semibold text-ink-gray-8`), and on the right a
  ghost **Suggest again** button with `lucide-sparkles`. While the step runs, the button
  shows its loading state and the section shows "Wikify is reading the PDF".
- Body: `grid gap-x-6 gap-y-5 sm:grid-cols-2`. One field per Wikify Filter by
  `sort_order`:
  - A `MultiSelect` with the filter's label as `label`, every value of the filter as
    options, and the effective values as the model. A filter with `allow_multiple` off
    uses a `Select` with a "Not set" option instead.
  - A `description` that says where the values came from:

    | Source | Text |
    |---|---|
    | Inherited | "From project <project name>" |
    | Set by Wikify | "Wikify, p.<page_no>: "<evidence>"". With two or more picks, the first one and "+n more" with the rest in a tooltip. |
    | Set by a user | "Set on this document" |
    | None | The filter's `empty_label` |

  - A value with `needs_review` shows a violet **New** badge with `lucide-sparkles` next
    to the field label, with the tooltip "Wikify added this value. An admin can keep,
    merge or remove it in Settings."
- Changing a field calls `set_values` and refreshes the timeline. A change back to the
  project's values clears the import's rows for that filter.
- Users without write permission on the import see the same fields, disabled.
- A failed import with no sections hides the section. A Processing import shows the
  fields disabled with "Wikify sorts the document after it reads it."

## 4. Phones

The number strip keeps its two columns. The categories grid is one column. Nothing
scrolls sideways.

## 5. Tests

- Playwright: open an import with no tab, expect Overview. Open `/activity`, expect
  `/overview`. Open an old `/overview?spot=<id>` link, expect the Pages tab with the spot.
- Playwright: change Campus on the Overview, reload, see "Set on this document" and a
  "Changed categories" step in the timeline.

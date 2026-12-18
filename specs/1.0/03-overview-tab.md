# 1.0: Overview Tab

The import's Activity tab becomes **Overview** and opens first. It shows the number strip,
the document's categories and the activity timeline.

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
3. **Timeline.** Unchanged.

## 3. Categories section

- Heading "Categories" (`text-base-semibold text-ink-gray-8`). Hidden when no filter
  exists.
- Body: `grid gap-x-6 gap-y-5 sm:grid-cols-2`. One field per Wikify Filter by
  `sort_order`: a `MultiSelect` with every value of the filter as options, or a `Combobox`
  with a button trigger and a "Not set" option when `allow_multiple` is off. Both have a
  search box and a footer.
- A single select saves on change. A multi select saves when it closes, only if the
  values changed. Each save calls `set_values` for that filter.
- The menu of a single select lists the current value first. It opens with the first row
  highlighted, so Enter keeps the value.
- Users without write permission on the import see the same fields, disabled.
- **Add a value.** A System Manager sees "Add department" (the label of the filter) at the
  end of the menu. It opens the same prompt as **Add value** in Settings, with the name
  filled in from the search box. The new value is added to the list and set on this
  document. On a multi select, the values already picked stay.
- A name that the filter already has, ignoring case and spaces, is refused. The prompt stays
  open and shows the error.
- Tab moves from the search box to the footer. Enter or Space opens the prompt. When the
  prompt closes, focus returns to the field.
- A filter with no values says "No values yet". Users who are not a System Manager also see
  "Ask an admin to add one." and no add row.

## 4. Phones

The number strip keeps its two columns. The categories grid is one column. Nothing
scrolls sideways.

## 5. Tests

- Playwright: open an import with no tab, expect Overview. Open `/activity`, expect
  `/overview`. Open an old `/overview?spot=<id>` link, expect the Pages tab with the spot.
- Playwright: set Campus on the Overview, reload, see the value kept.
- Playwright: add a document type on the Overview, reload, see the value kept. Add the same
  name again, see the error.

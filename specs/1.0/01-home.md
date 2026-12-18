# 1.0: Home

Home lists every published wiki page the user can read. The user narrows the list with
filters and search. Clicking a page opens it in the wiki.

Prototype: https://sketch.frappe.io/u/gajjug004/wikify-library-home (version 6). The
prototype's Upload dialog and its `/categories` page are not part of Home. See
[`02-categories.md`](02-categories.md).

## 1. Route and navigation

- Route `/home`, name `Home`, page `frontend/src/pages/Home.vue`. `/` redirects to `/home`.
- `DESTINATIONS` in `frontend/src/data/navigation.js` gets Home first, with icon
  `lucide-house`. Projects stays second.
- The page title is "Home".

## 2. Layout

Top to bottom, inside the page scroll:

1. **Page header.** Title "Home". On the right: a search input with placeholder
   "Search pages" (accessible name "Search wiki pages") and a ghost clear button while it
   has text, and the solid **Upload PDF** button, which opens the existing
   `NewImportDialog`. Every import needs a project, so opened from Home the dialog
   first asks for one. On phones the button shows only its icon, with the label as
   `aria-label`.
2. **Filter bar**, sticky at the top of the scroll area from `sm` up, with a bottom border.
   - One `MultiSelect` per group, in this order: Project, then each Wikify Filter by
     `sort_order`. The button always shows the group name, followed by the number of
     picked values when there are any. Each option shows its count as a suffix. Groups
     with fewer than 8 options have no search box. The menu footer has only **Clear**,
     shown when the group has values.
   - The view switch (`TabButtons`, icons `lucide-list` and `lucide-layout-grid`, labels
     List and Grid as accessible text) sits at the right end.
   - With any filter on, a second row shows one removable chip per value
     (`Button size="sm" variant="outline"`, the filter's icon on the left, `lucide-x` on
     the right) and a ghost **Clear all**.
   - Phones: the selects sit in one row that scrolls sideways under a fade, and a
     hairline divider separates the view switch.
   - While loading, the bar shows the groups from the last visit (saved in
     `localStorage` under `wikify.home.shape`), dimmed and disabled. A first visit shows
     skeleton pills.
3. **Number strip.** See section 4.
4. **Results.** The list or the grid. See section 5.

## 3. Filters

- Groups: **Project**, then every Wikify Filter. Options are the filter's Wikify
  Categories, sorted by count, then by name.
- Matching: OR inside one group, AND across groups (D6). A page matches a filter value
  when its import holds it ([`02-categories.md`](02-categories.md) section 3).
- A document with no value for a filter matches nothing in it, unless the filter has
  **Empty means all** on. Then the document matches every value. Campus has it on, so a
  document for "All campuses" shows under North Campus too. Its pages count toward every
  option of that filter.
- An option's count is the number of pages that would match if the user picked only that
  value in that group, with every other group unchanged. Options with a count of 0 stay
  in the list.
- Search matches the page title, case-insensitive, and also narrows the counts.
- State lives in the URL query: `?department=<category>&campus=<category>&q=<text>`. A
  group with several values repeats its key. Keys are `project` and each Wikify Filter
  name in snake case (`frappe.scrub`, so Document type is `document_type`). Unknown keys
  and values are ignored. Back and forward restore the filters.

## 4. Number strip

One row of items with `divide-x` from `sm` up, no outer border. Phones show a 3-column grid,
or 2 columns when exactly four items show, so no item sits alone on a row.
Each item is a label (`text-sm text-ink-gray-5`) and a value
(`text-base sm:text-lg font-semibold tabular-nums`).

| Item | Value |
|---|---|
| Pages | Pages that match |
| Documents | Imports with at least one matching page |
| Projects | Projects with at least one matching page |
| One item per filter with **Show in numbers** on | Distinct values of that filter that the matching imports hold. An empty value adds nothing, even with **Empty means all** on. The label is the filter's plural label. |

- When the Pages value differs from its total, each value is followed by `/ <total>` in
  `text-sm font-normal text-ink-gray-5`. The check reads the numbers on screen, not the
  URL, so a refetch never shows "294 / 294". While filtered, items with a value of 0 are
  hidden, and so is the item of any group that has a picked value. The total for Pages, Documents and Projects is
  the unfiltered count. The total for a filter item is the number of values the filter
  has.
- The strip is hidden when no page matches.
- Loading: each value is a `Skeleton`. The labels come from the last visit. A first
  visit shows Pages, Documents and Projects plus two unlabeled placeholders, and the
  list shows three placeholder columns.

## 5. Results

### List (default)

frappe-ui `List` in table mode, `row-height` 56. Columns:

| Column | Width | Content |
|---|---|---|
| Page | `minmax(0,2.2fr)` | Page title (`text-base-medium text-ink-gray-9`), and under it the import title with `lucide-file-text` (`text-sm text-ink-gray-5`) |
| One column per filter with **Show in list** on, by `sort_order`, except a filter with exactly one picked value | `minmax(0,1fr)` | The values, comma separated. When empty, the filter's **Empty label** ("All campuses" for Campus, "Not set" by default) in `text-ink-gray-5`. |
| Updated | `6.5rem`, right aligned | `modified` of the page, relative ("2 days ago") |

- Every cell truncates with the full text in `title`.
- The row is a link to `/<route>` (D3).
- Filter columns share the width by the length of their two longest option labels (or
  the Empty label), from `1fr` up to `1.6fr`, so a long value is not cut next to a column
  of short words. Options do not change with the search or filters, so columns stay put.
  The weight is saved with the layout, so the loading state has the same columns. A
  lone filter column is `minmax(0,16rem)` and sits next to Updated.
- Columns are 1rem apart (`--list-gap`). Rows are `data-interactive`, so the dividers
  fade on hover, with a press tint and a focus ring on the link.
- Phones: no table. Each row is the title (two lines at most), then the import title with
  `lucide-file-text`, the filter values after a dimmed "/" (", " inside a filter, " · " between filters), and a short relative date
  ("4d", full date on hover). The document name keeps its full width up to 60% of the
  line, the values take the rest and wrap to a second line at most, and the date stays at the
  right edge of the first line. When every row comes from one document, the
  document name drops out and the values get the whole line, the same way a filter with
  one picked value drops its column. Empty labels are left out on phones to save room.
- `ListHeader` gets `px-3` so its cells line up with the row cells.

### Grid

`grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4`. Each card is a link to
`/<route>` with:

- the page title (`text-base-medium text-ink-gray-9`, two lines at most),
- the import title with `lucide-file-text` and the relative date after a "·"
  (`text-xs text-ink-gray-5`),
- an excerpt: the first 200 characters of the page's markdown with the markup removed,
  two lines at most,
- one badge per **Show in list** filter (the same columns as the list), with the
  filter's icon and the values comma separated, truncated. Values use a subtle badge. A
  filter with no value shows its **Empty label** as an outline badge, as the list does.
  The badges get the full card width.

### Order, paging and states

- Order: the newest `modified` first.
- The API returns 50 pages at a time. A **Load more** button under the results fetches
  the next 50, with "<shown> of <matching>" under it. Changing a filter or the search starts again from the first page.
- Loading: 8 skeleton rows in the list, 6 skeleton cards in the grid. Each skeleton card
  has the same border, height and lines as a real card.
- Refetch: the old list and numbers stay, at 60% opacity, until the new data lands.
  Switching List and Grid fades (150ms in, 100ms out).
- No published pages at all: an empty state "No wiki pages yet" with "Upload a PDF.
  Wikify turns it into a wiki." and the solid Upload PDF button.
  The header button, search, filter bar and numbers are hidden.
- Nothing matches: the title and button depend on what is on. Search only: "No pages
  match “<q>”", "Try another word.", **Clear search**. Filters only: "No pages match
  these filters", "Remove a filter to see more.", **Clear filters**. Both: "No pages
  match", "Change the search or remove a filter.", **Clear all**. The copy follows the results on
  screen, so it does not change before they do, and the panel dims while new results load.
- Load fails: "Could not load pages", "Something went wrong. Try again in a moment.",
  and **Try again**. The search, filter bar and numbers are hidden. A failed refetch
  keeps the old list and shows a toast.
- The view choice is saved in `localStorage` under `wikify.home.view` (D4).

## 6. API

`wikify.api.home.get_home(filters: dict | None, search: str | None, start: int = 0, limit: int = 50)`

```
{
  "pages": [
    {"name", "title", "route", "modified", "excerpt",
     "import": {"name", "title", "project"},
     "values": {"<group key>": [{"name", "label"}]}}
  ],
  "has_more": bool,
  "numbers": [{"key", "label", "value", "total", "top": {"label", "count"} | null}],
  "groups": [{"key", "label", "plural_label", "icon", "selected": [<name>],
              "show_in_list", "show_in_numbers", "empty_label", "empty_means_all",
              "options": [{"name", "label", "count"}]}]
}
```

How it works:

1. Readable imports: `frappe.get_list("Wikify Import", filters={"status": "Published"})`
   with the import's `project`, `wiki_space` and the Source Document's
   `wiki_root_group`. `get_list` applies the user's permissions.
2. Values per import: one query over the `Wikify Category Link` rows of these imports
   (`import_values`).
3. Page counts per import: one SQL query joins `tabWiki Document` to the root groups by
   `lft`/`rgt`, with `is_group = 0` and `is_published = 1`, grouped by import. The search
   adds a `title like` condition.
4. Filtering, option counts and numbers are computed in Python from the per-import counts.
   No page rows are loaded for this.
5. Page rows: one query for the visible window (`start`, `limit`), ordered by `modified`
   desc. The excerpt is built only for these rows.

Ceiling: step 2 to 4 hold every readable published import in memory. That is fine for a
few thousand imports. Past that, filter by import values in SQL.

## 7. Permissions

- Home needs read permission on Wikify Import (`has_app_permission`).
- The API returns only pages under imports from step 1, so a user never sees a page from
  a project they cannot read.
- The page link goes to the Wiki app. The wiki's own permissions decide if the user can
  open it. A published page in a published space is public.

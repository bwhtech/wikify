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
   "Search wiki pages", and the solid **Upload PDF** button, which opens the existing
   `NewImportDialog`. Every import needs a project, so opened from Home the dialog
   first asks for one. On phones the button shows only its icon, with the label as
   `aria-label`.
2. **Filter bar**, sticky at the top of the scroll area, with a bottom border.
   - One `MultiSelect` per group, in this order: Project, then each Wikify Filter by
     `sort_order`. The placeholder is the group name. Each option shows its count as a
     suffix.
   - The view switch (`TabButtons`, icons `lucide-list` and `lucide-layout-grid`, labels
     List and Grid as accessible text) sits at the right end.
   - With any filter on, a second row shows one removable chip per value
     (`Button size="sm" variant="outline"`, the filter's icon on the left, `lucide-x` on
     the right) and a ghost **Clear all**.
   - Phones: the selects wrap into two columns.
3. **Number strip.** See section 4.
4. **Results.** The list or the grid. See section 5.

## 3. Filters

- Groups: **Project**, then every Wikify Filter. Options are the filter's Wikify
  Categories, sorted by count, then by name.
- Matching: OR inside one group, AND across groups (D6). A page matches a filter value
  when its import's effective values include it (see inheritance in
  [`02-categories.md`](02-categories.md) section 3).
- An option's count is the number of pages that would match if the user picked only that
  value in that group, with every other group unchanged. Options with a count of 0 stay
  in the list.
- Search matches the page title, case-insensitive, and also narrows the counts.
- State lives in the URL query: `?department=<category>&campus=<category>&q=<text>`. A
  group with several values repeats its key. Keys are `project` and each Wikify Filter
  name in snake case (`frappe.scrub`, so Document type is `document_type`). Unknown keys
  and values are ignored. Back and forward restore the filters.

## 4. Number strip

One bordered strip, `grid-cols-2 sm:grid-cols-3 xl:grid-cols-<n>` with `xl:divide-x`. Each
item is a label (`text-sm text-ink-gray-5`) and a value
(`text-2xl font-semibold tabular-nums`).

| Item | Value |
|---|---|
| Pages | Pages that match |
| Documents | Imports with at least one matching page |
| Projects | Projects with at least one matching page |
| One item per filter with **Show in numbers** on | Distinct values of that filter across the matching imports. The label is the filter's plural label. |

- With any filter or search on, each value is followed by `/ <total>` in
  `text-sm font-normal text-ink-gray-5`. The total for Pages, Documents and Projects is
  the unfiltered count. The total for a filter item is the number of values the filter
  has.
- Each item's tooltip names the value with the most matching pages, for example "Most
  in Student Affairs (13)". Pages has no such value, so its tooltip reads "About <n> per
  document".
- Loading: each value is a `Skeleton` (`h-6 w-12`).

## 5. Results

### List (default)

frappe-ui `List` in table mode, `row-height` 56. Columns:

| Column | Width | Content |
|---|---|---|
| Page | `minmax(0,2.2fr)` | Page title (`text-base text-ink-gray-8`), and under it the import title with `lucide-file-text` (`text-sm text-ink-gray-5`) |
| One column per filter with **Show in list** on, by `sort_order` | `minmax(0,1fr)` | The values, comma separated. When empty, the filter's **Empty label** ("All campuses" for Campus, "Not set" by default). |
| Updated | `6.5rem`, right aligned | `modified` of the page, relative ("2 days ago") |

- Every cell truncates with the full text in `title`.
- The row is a link to `/<route>` (D3).
- Below 760 px the table scrolls sideways inside its own box. The page never scrolls
  sideways.
- `ListHeader` gets `px-3` so its cells line up with the row cells.

### Grid

`grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4`. Each card is a link to
`/<route>` with:

- the import title (`text-xs text-ink-gray-5`),
- the page title (`text-base-semibold`, two lines at most),
- an excerpt: the first 200 characters of the page's markdown with the markup removed,
  two lines at most,
- one badge per **Show in list** filter: outline badges with the filter's icon for a
  filter with one value, subtle badges for the first two values of a filter with more,
  and a `+n` badge for the rest. A filter with no value shows its **Empty label** as an
  outline badge, as the list does,
- a footer with "Updated <relative time>".

### Order, paging and states

- Order: the newest `modified` first.
- The API returns 50 pages at a time. A **Load more** button under the results fetches
  the next 50. Changing a filter or the search starts again from the first page.
- Loading: 8 skeleton rows in the list, 6 skeleton cards in the grid.
- No published pages at all: an empty state "No wiki pages yet" with "Upload a PDF.
  Wikify turns it into a wiki and sorts it for you." and the Upload PDF button.
- Filters match nothing: "No pages match these filters", "Remove a filter or search for
  something else.", and a **Clear filters** button.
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
              "show_in_list", "show_in_numbers", "empty_label",
              "options": [{"name", "label", "count"}]}]
}
```

How it works:

1. Readable imports: `frappe.get_list("Wikify Import", filters={"status": "Published"})`
   with the import's `project`, `wiki_space` and the Source Document's
   `wiki_root_group`. `get_list` applies the user's permissions.
2. Effective values per import: one query over `Wikify Category Link` rows for these
   imports and their projects, then the inheritance rule. Done in Python.
3. Page counts per import: one SQL query joins `tabWiki Document` to the root groups by
   `lft`/`rgt`, with `is_group = 0` and `is_published = 1`, grouped by import. The search
   adds a `title like` condition.
4. Filtering, option counts and numbers are computed in Python from the per-import counts.
   No page rows are loaded for this.
5. Page rows: one query for the visible window (`start`, `limit`), ordered by `modified`
   desc. The excerpt is built only for these rows.

Ceiling: step 2 to 4 hold every readable published import in memory. That is fine for a
few thousand imports. Past that, store the effective values on the import and filter in
SQL.

## 7. Permissions

- Home needs read permission on Wikify Import (`has_app_permission`).
- The API returns only pages under imports from step 1, so a user never sees a page from
  a project they cannot read.
- The page link goes to the Wiki app. The wiki's own permissions decide if the user can
  open it. A published page in a published space is public.

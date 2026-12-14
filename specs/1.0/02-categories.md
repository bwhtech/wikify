# 1.0: Categories

Filters such as Department and Campus, and their values, are data. Projects and imports
carry values. Wikify picks values for each import after parsing, and adds new values to
filters that allow it.

Prototype: https://sketch.frappe.io/u/gajjug004/wikify-library-home, the `/categories`
page and the Upload dialog's review step. In the app the first becomes the Settings tab
(section 6) and the second becomes the Overview panel
([`03-overview-tab.md`](03-overview-tab.md)), because the parse job runs in the
background and the upload dialog closes before Wikify reads the PDF.

## 1. Words

| Word | Meaning |
|---|---|
| Filter | A way to group pages: Department, Campus, Category, Document type. DocType **Wikify Filter**. |
| Value | One option of a filter: Finance, North Campus, Hostel. DocType **Wikify Category**. |
| Effective values | The values an import has after inheritance (section 3). Home and the Overview use these. |

The UI says "filter" and "value" only in admin screens. Elsewhere it shows the filter's
label ("Department") and the value's label ("Finance").

## 2. Data model

### Wikify Filter (new DocType)

Named by `label` (`autoname: field:label`).

| Field | Type | Notes |
|---|---|---|
| `label` | Data, reqd, unique | "Department" |
| `plural_label` | Data | "Departments". Used in the Home number strip. Defaults to `label` + "s". |
| `icon` | Data | A lucide class, such as `lucide-building-2`. Default `lucide-tag`. |
| `description` | Small Text | Shown to the admin and sent to the model. |
| `ai_can_add` | Check | Wikify may create new values. |
| `allow_multiple` | Check | An import may hold more than one value. Off: Wikify picks at most one. |
| `show_in_list` | Check | A column in the Home list and a badge on the grid card. |
| `show_in_numbers` | Check | An item in the Home number strip. |
| `empty_label` | Data | What Home shows when an import has no value. Default "Not set". |
| `sort_order` | Int | Order in the filter bar, the list and the Overview panel. |

Seeded in `after_install` and by a patch, only when the table is empty:

| label | icon | ai_can_add | allow_multiple | show_in_list | show_in_numbers | empty_label |
|---|---|---|---|---|---|---|
| Department | `lucide-building-2` | 0 | 0 | 1 | 1 | Not set |
| Campus | `lucide-map-pin` | 0 | 1 | 1 | 1 | All campuses |
| Category | `lucide-tag` | 1 | 1 | 1 | 0 | Not set |
| Document type | `lucide-file-text` | 1 | 0 | 0 | 0 | Not set |

No values are seeded. The admin adds departments and campuses.

### Wikify Category (new DocType)

Autoname `hash`. Unique on (`filter`, `label`), checked case-insensitively in
`validate`.

| Field | Type | Notes |
|---|---|---|
| `filter` | Link Wikify Filter, reqd | |
| `label` | Data, reqd | "North Campus" |
| `added_by` | Select `User`, `Wikify` | Who created it |
| `needs_review` | Check | Set when Wikify creates it. Cleared by Keep. |
| `created_from` | Link Wikify Import | The import whose PDF made Wikify create it |

### Wikify Category Link (new child DocType)

On **Wikify Project** (`categories`) and **Wikify Import** (`categories`), as a plain
Table.

| Field | Type | Notes |
|---|---|---|
| `category` | Link Wikify Category, reqd | |
| `filter` | Link Wikify Filter, read only | `fetch_from: category.filter`. Lets queries group by filter. |
| `added_by` | Select `User`, `Wikify` | |
| `page_no` | Int | Wikify only: the PDF page with the evidence |
| `evidence` | Small Text | Wikify only: a quote of at most 160 characters |

Project rows are always `added_by = User`.

### Permissions

Wikify Filter and Wikify Category: read for every role that can read Wikify Import, write
for System Manager. Editing an import's or a project's values needs write permission on
that document.

## 3. Inheritance

For each filter:

1. If the import has rows for the filter, its effective values are those rows.
2. Otherwise its effective values are the project's rows for the filter.
3. Otherwise it has none, and Home shows the filter's `empty_label`.

`wikify.categories.effective_values(imports: list[str]) -> dict[import, dict[filter, list[category]]]`
does this in one query for many imports. Home, the Overview and the API all use it.

Setting an import's values for a filter to exactly the project's values deletes the
import's rows for that filter, so later project changes flow through again.

## 4. How Wikify picks values

### Where it runs

A new step in `wikify/jobs/parse.py`, after `parse.done` and before `build_draft` (D9).
It is wrapped in its own `try`: on failure it logs `categorize.error` and the import goes
on to build the draft.

### Engine

`wikify/engine/categorize.py`, free of DocType access:

```
suggest(title, outline, sample, filters, call_model) -> list[Pick]
```

- `outline`: section titles with their PDF page ranges, at most 200 lines.
- `sample`: the text of the first 3 PDF pages and of the top-level sections' first
  paragraphs, at most 12,000 characters.
- `filters`: for each Wikify Filter, its label, description, `allow_multiple`,
  `ai_can_add` and its value labels.
- One model call with `outline_model` (D14). The model returns JSON:
  `{"picks": [{"filter", "value", "is_new", "page_no", "evidence"}]}`.

`suggest` cleans the answer before it returns it:

- A value that matches an existing label, ignoring case and spaces, becomes that value
  and `is_new` is false.
- A new value for a filter with `ai_can_add` off is dropped and logged in the step detail
  as "not added: <label>".
- At most 2 new values per filter per import, so one PDF cannot flood a filter.
- `allow_multiple` off keeps the first pick for that filter.
- A pick without `page_no` or `evidence` is dropped.

`wikify/engine/store.py` gets `apply_picks(import_name, picks)`, which:

1. creates the new Wikify Categories (`added_by = Wikify`, `needs_review = 1`,
   `created_from` = the import),
2. replaces the import's `added_by = Wikify` rows with the picks,
3. keeps every `added_by = User` row. A filter where the user set values is not touched.

A pick that equals the project's values for its filter is still stored, so the evidence
shows on the Overview.

### Suggest again

`wikify.api.categories.suggest_again(import_name)` enqueues the same step on the long
queue. It runs the same rules, so values the user set stay. The Overview shows the step
running.

### Existing imports

The Settings tab has **Sort existing documents**. It enqueues the step for every import
with a Source Document and no `added_by = Wikify` rows. It runs imports one at a time on
the long queue and logs to each import.

## 5. Log events

Added to the event table in [`../0.9/02-activity.md`](../0.9/02-activity.md):

| Event | Where | Meta |
|---|---|---|
| `categorize.start` | parse job and Suggest again | |
| `categorize.done` | same | `picks` (filter, value, is_new, page_no, evidence), `skipped` (labels not added) |
| `categorize.error` | same | `error` |
| `categories.set` | categories API, when a user changes an import's values | `filter`, `values` |

`get_activity` folds the `categorize.*` events into one step, "Sorted into categories".
Each `categories.set` event is its own step, "Changed categories", with the filter and
the new values as the summary. Its summary reads "4
values, 1 new". Its detail lists each pick with the page number and quote, and the
skipped labels.

## 6. Settings tab: Categories

A new tab in `AppSettingsDialog`, after the existing tabs, for System Managers only.

1. **Created by Wikify.** Shown when any value has `needs_review`. One row per value: the
   label, a badge with the filter, "From <import title> · <n> documents", and three
   buttons: **Keep** (clears `needs_review`), **Merge** and **Remove**.
2. **Filter switch.** `TabButtons` with one tab per filter. Under it, the filter's
   description and these switches: "Wikify can add new values" (`ai_can_add`), "Show in
   the Home list", "Show in the Home numbers". **Edit filter** opens a dialog for label,
   plural label, icon, description, empty label and "More than one value per document".
3. **Values.** A `List` with Name, Added by (Wikify with `lucide-sparkles`, or You), and
   Documents (imports whose effective values include it). The row menu has Rename, Merge
   into and Remove. **Add value** opens a prompt.
4. **New filter** in the tab header opens a prompt for the label and "Wikify can add new
   values".
5. **Sort existing documents** at the bottom (section 4).

Actions:

- **Merge A into B.** Same filter only. Every link to A points to B, duplicates are
  dropped, then A is deleted. The confirm text says how many documents move.
- **Remove.** Deletes the links and the value. The confirm text says how many documents
  lose it. The documents stay.
- **Delete a filter.** Allowed only when it has no values.

The sidebar shows no count. The Settings menu item shows a dot while any value needs
review.

## 7. Projects

`ProjectSettingsDialog` gets a **Categories** section with one `MultiSelect` per filter.
The description under each reads "Documents in this project get these values unless
they set their own." Project values are always set by people.

## 8. API

Module `wikify/api/categories.py`. Every write checks write permission on the import,
the project or System Manager.

| Method | Purpose |
|---|---|
| `get_filters(with_counts)` | Filters with their values and `needs_review`, for any signed-in user. `with_counts` is for System Managers: it adds each value's document count and the title of the import it came from. |
| `get_import_values(import_name)` | The import's effective values per filter, where they came from (project, Wikify, user), Wikify's page numbers and quotes, and whether the user can change them. The Overview reads this. |
| `set_values(doctype, name, filter, values)` | Set a project's or an import's values for one filter (`added_by = User`). Applies the rule in section 3. Logs `categories.set` for an import. |
| `suggest_again(import_name)` | Section 4 |
| `sort_existing()` | Section 4 |
| `keep(category)`, `rename(category, label)`, `merge(category, into)`, `remove(category)` | Section 6 |
| `save_filter(name, values)`, `delete_filter(name)` | Section 6 |

## 9. Tests

- `test_categorize.py`: the cleaning rules in section 4 with a fake `call_model`: a case
  mismatch maps to the existing value, a new value on a closed filter is dropped, the cap
  of 2 holds, `allow_multiple` off keeps one.
- `test_categories.py`: inheritance, the reset to project values, merge and remove, and
  that `apply_picks` never touches user rows.
- `test_home.py` in [`01-home.md`](01-home.md): a user without read on a project sees none
  of its pages.

# 1.0: Categories

Filters such as Department and Campus, and their values, are data. Categories are set at
the document level: each import holds its own values, set by hand on its Overview tab.
Projects hold none, and Wikify does not pick values from the PDF.

Prototype: https://sketch.frappe.io/u/gajjug004/wikify-library-home, the `/categories`
page. In the app it becomes the Settings tab (section 5).

## 1. Words

| Word | Meaning |
|---|---|
| Filter | A way to group pages: Department, Campus, Category, Document type. DocType **Wikify Filter**. |
| Value | One option of a filter: Finance, North Campus, Hostel. DocType **Wikify Category**. |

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
| `description` | Small Text | Shown to the admin. |
| `allow_multiple` | Check | A document may hold more than one value. |
| `show_in_list` | Check | A column in the Home list and a badge on the grid card. |
| `show_in_numbers` | Check | An item in the Home number strip. |
| `empty_label` | Data | What Home shows when a document has no value. Default "Not set". |
| `empty_means_all` | Check | A document with no value matches every value on Home. Default off. |
| `sort_order` | Int | Order in the filter bar, the list and the Overview. |

Seeded in `after_install` and by a patch, only when the table is empty:

| label | icon | allow_multiple | show_in_list | show_in_numbers | empty_label | empty_means_all |
|---|---|---|---|---|---|---|
| Department | `lucide-building-2` | 0 | 1 | 1 | Not set | 0 |
| Campus | `lucide-map-pin` | 1 | 1 | 1 | All campuses | 1 |
| Category | `lucide-tag` | 1 | 1 | 0 | Not set | 0 |
| Document type | `lucide-file-text` | 0 | 0 | 0 | Not set | 0 |

A second patch turns `empty_means_all` on for the seeded Campus filter on sites that were
seeded before the field existed.

No values are seeded. The admin adds departments and campuses.

### Wikify Category (new DocType)

Autoname `hash`. Unique on (`filter`, `label`), checked case-insensitively in
`validate`.

| Field | Type | Notes |
|---|---|---|
| `filter` | Link Wikify Filter, reqd | |
| `label` | Data, reqd | "North Campus" |

### Wikify Category Link (new child DocType)

On **Wikify Import** (`categories`) only, as a plain Table.

| Field | Type | Notes |
|---|---|---|
| `category` | Link Wikify Category, reqd | |
| `filter` | Link Wikify Filter, read only | `fetch_from: category.filter`. Lets queries group by filter. |

### Permissions

Wikify Filter and Wikify Category: write for System Manager. Any signed-in user reads the
labels through `get_filters`. Changing a document's values needs write permission on
the import.

## 3. Values on documents

Each import holds its own values. Two documents in one project can differ.
`wikify.categories.import_values(imports)` returns `{import: {filter: [category]}}` in
one query. Home uses it.

`set_values` writes the child rows directly, so a running parse job's `db_set` on the
import never races a full `save()` of it.

## 4. Overview

The Overview tab has a **Categories** section. See
[`03-overview-tab.md`](03-overview-tab.md) section 3.

## 5. Settings tab: Categories

A tab in `AppSettingsDialog`, after the existing tabs, for System Managers only.

1. **Filter switch.** `TabButtons` with one tab per filter. Under it, the filter's
   description. **Edit filter** opens a dialog for label, icon, description, "More than
   one value per document", "Show as a column in the Home list", "Show a count at the
   top of Home", plural label, empty label and "A document with no value matches every
   value".
2. **Values.** A `List` with Name and Documents (imports that hold the value). The row menu has Rename, Merge into and Remove. **Add value** opens a prompt.
3. **New filter** opens a prompt for the label.

Actions:

- **Merge A into B.** Same filter only. Every link to A points to B, duplicates are
  dropped, then A is deleted. The confirm text says how many documents move.
- **Remove.** Deletes the links and the value. The confirm text says how many documents
  lose it. The documents stay.
- **Delete a filter.** Allowed only when it has no values.
- **One value only.** Turning off "More than one value" is refused while a document
  holds two values of that filter.

## 6. API

Module `wikify/api/categories.py`.

| Method | Purpose |
|---|---|
| `get_filters(with_counts)` | Filters with their values, for any signed-in user. `with_counts` is for System Managers: it adds each value's document count. |
| `get_import_values(import_name)` | The import's values per filter, and whether the user can change them. Needs read permission. |
| `set_values(import_name, filter, values)` | Set one filter's values on an import. Needs write permission on the import. |
| `rename(category, label)`, `merge(category, into)`, `remove(category)` | Section 5 |
| `save_filter(name, values)`, `delete_filter(name)` | Section 5 |

## 7. Tests

- `test_categories.py`: values by filter, documents in one project keep their own
  values, setting one filter keeps the others, single-value and wrong-filter checks, a
  reader sees but cannot change values, merge, remove, document counts, rename, filter
  admin, seeding.
- `test_home.py` in [`01-home.md`](01-home.md): pages take their import's values, and a
  user without read on a project sees none of its pages.
- Playwright: set Campus on the Overview and reload (`overview.spec.ts`). Set Campus on a
  document, then filter Home by it (`home.spec.ts`).

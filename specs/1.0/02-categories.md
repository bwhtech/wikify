# 1.0: Categories

Filters such as Department and Campus, and their values, are data. Categories are set at
the document level: each import holds its own values, set by hand on its Overview tab.
A project can hold defaults, and each new document copies them at upload. Wikify does not
pick values from the PDF.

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
| `set_on_project` | Check | A project can hold a default for this filter (section 3). Default off. |
| `sort_order` | Int | Order in the filter bar, the list and the Overview. |

Seeded in `after_install` and by a patch, only when the table is empty:

| label | icon | allow_multiple | show_in_list | show_in_numbers | empty_label | empty_means_all | set_on_project |
|---|---|---|---|---|---|---|---|
| Department | `lucide-building-2` | 0 | 1 | 1 | Not set | 0 | 1 |
| Campus | `lucide-map-pin` | 1 | 1 | 1 | All campuses | 1 | 1 |
| Category | `lucide-tag` | 1 | 1 | 0 | Not set | 0 | 0 |
| Document type | `lucide-file-text` | 0 | 0 | 0 | Not set | 0 | 0 |

Two more patches help sites that were seeded before these fields existed. One turns
`empty_means_all` on for Campus. The other turns `set_on_project` on for Department and
Campus.

Document type is seeded with eight values: Policy, Rules, Handbook, Procedure, Circular,
Form, Report and Brochure. They are added with the filters. A patch adds them on sites that
already have the filter, only when Document type has no values at all, so the list of an
admin is never changed. Department, Campus and Category get no values. The admin adds them
in Settings or on a document ([`03-overview-tab.md`](03-overview-tab.md) section 3).

### Wikify Category (new DocType)

Autoname `hash`. Unique on (`filter`, `label`), checked case-insensitively in
`validate`.

| Field | Type | Notes |
|---|---|---|
| `filter` | Link Wikify Filter, reqd | |
| `label` | Data, reqd | "North Campus" |

### Wikify Category Link (new child DocType)

On **Wikify Import** (`categories`) and **Wikify Project** (`categories`), as a plain
Table. The rows on a project are its defaults.

| Field | Type | Notes |
|---|---|---|
| `category` | Link Wikify Category, reqd | |
| `filter` | Link Wikify Filter, read only | `fetch_from: category.filter`. Lets queries group by filter. |

### Permissions

Wikify Filter and Wikify Category: create and write for System Manager. Any signed-in user
reads the labels through `get_filters`. Changing values needs write permission on the
import or the project that holds them.

## 3. Values on documents and project defaults

Each import holds its own values. Two documents in one project can differ.
`wikify.categories.get_values(names, doctype)` returns `{name: {filter: [category]}}` in
one query. Home uses it for imports.

A project holds defaults for the filters with **Set on project** on:

- Wikify Import copies them in `before_insert`, so a single upload, a batch upload and any
  other new import get them.
- Only filters that have **Set on project** on at that moment are copied. If the new
  import already has values for a filter, it keeps those.
- After that the import and the project are separate. Changing or clearing a value on one
  document leaves the project and the other documents alone. Changing the project leaves
  existing documents alone. Retry keeps the values of the import.
- Home, the document counts and the Overview read only the rows on imports.
- When an admin turns **Set on project** off, the project keeps its rows. They are hidden
  and not copied.

The defaults are set in the **New Project** and **Project settings** dialogs: one field per
filter with **Set on project** on, and no heading. An empty field shows the filter's
`empty_label`. The text below the fields says "New documents start with these values."
Project settings adds "Existing documents stay the same." With no such filter, neither the
fields nor the text show.

Save in Project settings sends only the filters that changed, in the same request as the
other fields, so a failed save changes none of them. If nothing changed, Save only closes
the dialog.

A System Manager can add a value from these fields, as on the Overview. The value is
created at once. It becomes a default when the project is created or saved.

`set_values` writes the child rows directly, so a running parse job's `db_set` on the
import never races a full `save()` of it.

## 4. Overview

The Overview tab has a **Details** section. See
[`03-overview-tab.md`](03-overview-tab.md) section 3.

## 5. Settings tab: Filters

A tab in `AppSettingsDialog`, after the existing tabs, for System Managers only.

1. **Filter switch.** `TabButtons` with one tab per filter. Under it, the filter's
   description. **Edit filter** opens a dialog for label, icon, description, "More than
   one value per document", "Show as a column in the Home list", "Show a count at the
   top of Home", plural label, empty label, "A document with no value matches every
   value" and "Set a default on each project".
2. **Values.** A `List` with Name and Documents (imports that hold the value). The row menu has Rename, Merge into and Remove. **Add value** opens a prompt.
3. **New filter** opens a prompt for the label.

Actions:

- **Merge A into B.** Same filter only. Every link to A points to B, duplicates are
  dropped, then A is deleted. Links on projects move too. The confirm text says how many
  documents move.
- **Remove.** Deletes the links and the value. The confirm text says how many documents
  lose it. The documents stay. Projects that use it as a default lose it.
- **Delete a filter.** Allowed only when it has no values.
- **One value only.** Turning off "More than one value" is refused while a document or a
  project holds two values of that filter.

The assistant can do the same work, and more in one step: `wikify/agent/tools/filters.py`
manages filters and their values, and `documents.py` sets values on many documents and on
project defaults. Both use the functions of section 6, so the same rules and roles apply. Every
change shows an approval card. For a merge or a delete, it says how many documents, pages and
projects use the value.

## 6. API

Module `wikify/api/categories.py`.

| Method | Purpose |
|---|---|
| `get_filters(with_counts)` | Filters with their values, for any signed-in user. `with_counts` is for System Managers: it adds each value's document count. |
| `get_values(doctype, name)` | The values per filter on an import or a project, and whether the user can change them. Needs read permission on it. |
| `set_values(doctype, name, filter, values)` | Set one filter's values on an import or a project. Needs write permission on it. Refused on a project when the filter has **Set on project** off. |
| `rename(category, label)`, `merge(category, into)`, `remove(category)` | Section 5 |
| `save_filter(name, values)`, `delete_filter(name)` | Section 5 |

`get_values` and `set_values` refuse any other DocType. The Project settings dialog saves
through `wikify.api.projects.update_project(defaults)`, where `defaults` is
`{filter: [category]}` with only the filters that changed.

## 7. Tests

- `test_categories.py`: values by filter, documents in one project keep their own
  values, setting one filter keeps the others, single-value and wrong-filter checks, a
  reader sees but cannot change values, only a System Manager creates a value, merge,
  remove, document counts, rename, filter admin, seeding the filters and values, and the
  patches. Project defaults: copied onto a new document, separate after that, not settable
  or copied with the flag off, kept to project writers, copied for an uploader who is not
  an admin, and changed by merge and remove.
- `test_imports_api.py`: single and batch uploads copy the defaults, and Retry keeps the
  import's values.
- `test_home.py` in [`01-home.md`](01-home.md): pages take their import's values, and a
  user without read on a project sees none of its pages.
- Playwright: set Campus on the Overview and reload, and add a document type there
  (`overview.spec.ts`). Set Campus on a document, then filter Home by it (`home.spec.ts`).

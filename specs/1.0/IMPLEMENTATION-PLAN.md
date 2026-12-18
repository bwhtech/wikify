# 1.0 Implementation Plan: Tracer-Bullet Slices

Numbering continues the spine (0.9 ended at 44). This release starts at **45**. Each
slice cuts through every layer it touches and ends in something you can demo.

> The behavior is defined in [`01-home.md`](01-home.md),
> [`02-categories.md`](02-categories.md) and [`03-overview-tab.md`](03-overview-tab.md).
> This file sets only the delivery order.

## Slice map

| # | Slice | Type | Blocked by | Status |
|---|---|---|---|---|
| 45 | Data model: Wikify Filter, Wikify Category, Wikify Category Link on Import, seed patch and `after_install`, `get_values`, `set_values`. | AFK | none | |
| 46 | Overview tab: rename Activity to Overview, make it the default, the redirects in 03 section 1, the Details section with manual editing | HITL | 45 | |
| 48 | Settings tab Filters: Edit filter, values list with Rename, Merge into, Remove, New filter | HITL | 45 | |
| 49 | Home: `get_home`, `/home` and the `/` redirect, navigation, filter bar with counts and URL state, number strip, list view with links to the wiki, search, Load more, empty and loading states | HITL | 45 | |
| 50 | Home grid view and the saved view choice, phones, dark mode, Playwright suite for Home and Overview | HITL | 49 | |
| 51 | An empty Campus matches every campus on Home: `empty_means_all` on Wikify Filter, the patch for seeded sites, matching and option counts, the checkbox in Edit filter | AFK | 48, 49 | |
| 52 | Project defaults for Department and Campus: `set_on_project` on Wikify Filter, the patch for seeded sites, `categories` on Wikify Project, the copy onto each new import, the "New documents start with" section in New Project and Project settings | HITL | 46, 48 | |
| 53 | Values ready to pick: eight seeded values for Document type, the patch for seeded sites, "Add a value" in the category fields on the Overview and in Project settings | HITL | 46, 48, 52 | |

45 ships the data model. 46 lets a user set departments and campuses on each document
from its Overview. 48 lets an admin keep the list of values tidy. 49 can start right
after 45 and gives readers the new landing page. 50 finishes the grid, the phone layout
and the tests. 51 makes a document for all campuses show under each campus. 52 lets a
project give its new documents a department and campuses to start with. 53 gives a fresh
site document types to pick from, and lets an admin add a value without leaving the
document. Slice 47 (Wikify picks values per PDF) is dropped: values are set by hand.

---

## Verification

Same protocol as 0.9 on **`wikify.localhost`** (Administrator / admin). `bench start`
must run for slices 48 and 49 (realtime).
`bench --site wikify.localhost run-tests --app wikify` and
`npm --prefix frontend test` stay green throughout.

After each HITL slice, take screenshots at 1440 px and 390 px, light and dark, and
compare them with the prototype (version 6).

| Check | Expect |
|---|---|
| Fresh site after migrate | Four filters exist with the seeded settings. Document type has its eight values. The other three have none. |
| Add a value from a field on a document's Overview | It is in the list and set on that document, and stays after a reload. On Campus, the values already picked stay. The same name again is refused with an error in the prompt. A user who is not a System Manager has no add row. |
| Set Department Finance on a document's Overview | It stays after a reload. Home with Department = Finance lists that document's published pages and not its project's other documents. |
| Set Department Finance in Project settings, then upload a PDF | The new document has Finance. Documents uploaded before do not change. Clear it on the new document, or change the project: neither one changes the other. |
| Create a project with Department Finance, then upload a PDF | The first document has Finance. |
| Merge "Hostel life" into "Hostel" in Settings | Every document that had Hostel life now has Hostel once. Hostel life is gone. |
| Open `/` | Lands on `/home`. The list shows only pages of Published imports. |
| Filter Department = Student Affairs, Campus = North Campus | Rows, option counts and the number strip agree. Reload keeps the filters. Back clears the last change. |
| Leave Campus empty on a document, then filter Campus = North Campus | The document's pages are listed and counted under every campus. A document with an empty Department is not listed under any department. |
| Click a row | The published wiki page opens at `/<route>`. |
| Log in as a user who can read only one project | Home lists only that project's pages. The counts match. |
| Phone width (390 px) | No page-level horizontal scroll. The list scrolls inside its box. Filters wrap into two columns. |

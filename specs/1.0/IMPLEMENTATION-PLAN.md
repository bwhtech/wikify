# 1.0 Implementation Plan: Tracer-Bullet Slices

Numbering continues the spine (0.9 ended at 44). This release starts at **45**. Each
slice cuts through every layer it touches and ends in something you can demo.

> The behavior is defined in [`01-home.md`](01-home.md),
> [`02-categories.md`](02-categories.md) and [`03-overview-tab.md`](03-overview-tab.md).
> This file sets only the delivery order.

## Slice map

| # | Slice | Type | Blocked by | Status |
|---|---|---|---|---|
| 45 | Data model: Wikify Filter, Wikify Category, Wikify Category Link on Project and Import, seed patch and `after_install`, `effective_values`, `set_values`. Categories section in Project settings. | AFK | none | |
| 46 | Overview tab: rename Activity to Overview, make it the default, the redirects in 03 section 1, the Categories section with manual editing and the source notes, the `categories.set` event | HITL | 45 | |
| 47 | Wikify picks values: `engine/categorize.py`, `apply_picks`, the step in the parse job, the `categorize.*` events and the "Sorted into categories" activity step, Suggest again, evidence notes and New badges on the Overview | HITL | 46 | |
| 48 | Settings tab Categories: the review list (Keep, Merge, Remove), filter switches and Edit filter, values list with Rename, Merge into, Remove, New filter, Sort existing documents | HITL | 47 | |
| 49 | Home: `get_home`, `/home` and the `/` redirect, navigation, filter bar with counts and URL state, number strip, list view with links to the wiki, search, Load more, empty and loading states | HITL | 45 | |
| 50 | Home grid view and the saved view choice, phones, dark mode, Playwright suite for Home and Overview | HITL | 49 | |

45 ships alone: an admin can put departments and campuses on projects. 46 shows them on
every import. 47 is the core change: Wikify sorts each PDF and explains why. 48 lets an
admin keep the list of values tidy. 49 can start right after 45 and gives readers the
new landing page. 50 finishes the grid, the phone layout and the tests.

---

## Verification

Same protocol as 0.9 on **`wikify.localhost`** (Administrator / admin). `bench start`
must run for slices 47 to 49 (jobs and realtime).
`bench --site wikify.localhost run-tests --app wikify` and
`npm --prefix frontend test` stay green throughout.

After each HITL slice, take screenshots at 1440 px and 390 px, light and dark, and
compare them with the prototype (version 6).

| Check | Expect |
|---|---|
| Fresh site after migrate | Four filters exist with the seeded settings. No values. |
| Set Department Finance on a project | Each of its imports shows Finance with "From project <name>" on the Overview. |
| Set Department on one import to Academic Affairs, then back to Finance | The note reads "Set on this document", then "From project <name>" again. The import has no Department rows left. |
| Import the Hostel PDF with Category open and Campus closed | The timeline has "Sorted into categories". Each pick shows a page number and a quote. A new Category value has the New badge. A Campus value the model invented is listed as "not added". |
| Set Campus by hand, then Suggest again | Campus keeps the hand-set value. Other filters update. |
| Merge "Hostel life" into "Hostel" in Settings | Every import that had Hostel life now has Hostel once. Hostel life is gone. |
| Open `/` | Lands on `/home`. The list shows only pages of Published imports. |
| Filter Department = Student Affairs, Campus = North Campus | Rows, option counts and the number strip agree. Reload keeps the filters. Back clears the last change. |
| Click a row | The published wiki page opens at `/<route>`. |
| Log in as a user who can read only one project | Home lists only that project's pages. The counts match. |
| Phone width (390 px) | No page-level horizontal scroll. The list scrolls inside its box. Filters wrap into two columns. |

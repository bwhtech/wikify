# Wikify 1.0: Home and Categories

Readers find wiki pages by department, campus and category. Categories are set on each
document.

Prototype: https://sketch.frappe.io/u/gajjug004/wikify-library-home (version 6).
The prototype's document page stands in for the import page. The real Overview tab is
specified in [`03-overview-tab.md`](03-overview-tab.md).

## The gap

| Today | Problem |
|---|---|
| The app opens on Projects | A reader who wants "the hostel rules for North Campus" must know which project and which PDF holds them. |
| No categories | 0.4 had section types, and `243250f` removed them. Nothing records who owns a document or where it applies. |
| Activity tab is second, after Pages | The first thing a user sees on an import is the draft wiki, not what Wikify did or where the document belongs. |

## What 1.0 changes

- **Home.** A new landing page lists every published wiki page the user can read. Filters
  sit on top. A number strip shows how many pages, documents and projects match. The
  default view is a list. A grid view is one click away. Clicking a page opens it in the
  wiki. See [`01-home.md`](01-home.md).
- **Categories.** An admin defines filters such as Department and Campus and their
  values. Each document holds its own values, set on its Overview tab. A project can hold
  defaults that each new document starts with. See [`02-categories.md`](02-categories.md).
- **Overview tab.** The import's Activity tab becomes **Overview** and opens first. It
  shows the number strip, the document's categories and the activity timeline. The tabs
  are now Overview and Pages. See [`03-overview-tab.md`](03-overview-tab.md).

The delivery order is in [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md).

## Principles

1. **Readers start from what they need, not from where it is stored.** Home filters by
   department, campus and category, never by project first.
2. **Categories belong to the document.** Each import holds its own values. A project
   holds default values for filters such as Department and Campus. A new document copies
   them once, and the two are separate from then on.

## Decisions

| # | Decision | Answer |
|---|---|---|
| D1 | Landing page | **Home** at `/home`. `/` redirects to `/home`. The sidebar lists Home, then Projects. |
| D2 | What Home lists | Wiki pages, one row per page: `Wiki Document` rows with `is_group = 0` and `is_published = 1` under the root group of a **Published** import the user can read. Drafts in review are not listed. |
| D3 | Page click | Opens the published page at `/<route>`. It is a normal link, so Ctrl or Cmd click opens a new tab. |
| D4 | Views | List is the default. Grid is the other choice. The choice is saved per browser. |
| D5 | Numbers | A strip, not cards: Pages, Documents, Projects, and one item for each filter with **Show in numbers** on (Department and Campus when seeded). With a filter on, each item shows "matching / total". |
| D6 | Filter logic | Values inside one filter are OR. Filters are AND. Search matches the page title. Filters and search live in the URL. |
| D7 | Filters are data | The admin creates filters and values. Seeded filters: Department, Campus, Category and Document type. |
| D8 | Document level | Each import holds its own values, set by hand on its Overview. A project holds defaults for the filters with **Set on project** on (Department and Campus when seeded). They are copied onto each new import at upload. A later change to the project does not touch existing documents. Wikify does not pick values from the PDF. |
| D11 | Where admins manage filters | A **Filters** tab in the Settings dialog. |
| D12 | Import tabs | **Overview** (default) and **Pages**. `/import/<name>/activity` redirects to `overview`. `overview?spot=` links from 0.8 still redirect to `wiki` with the spot. |
| D13 | Per-page categories | Not in 1.0. A wiki page takes its import's values. See open question Q1. |
| D14 | Names on screen | The Settings tab is **Filters**, because Category is itself one of the filters. The section on the Overview is **Details**. The fields in New Project and Project settings have no heading, only a line of text below them. The seeded filter stays Category. |

## Open questions

| # | Question | Default if nobody answers |
|---|---|---|
| Q1 | Should Wikify tag each wiki page with its own categories, so the Hostel filter finds only the hostel chapter of the Student Handbook? | No. Pages take their import's values in 1.0. |
| Q2 | Should Home also list draft pages to users who can write the import? | No. Drafts stay on the import page. |

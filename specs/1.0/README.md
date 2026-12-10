# Wikify 1.0: Home and Categories

Readers find wiki pages by department, campus and category. Wikify sorts each PDF into
these categories as it reads it, and it can add a new category when nothing fits.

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
  values. Projects carry values, and imports inherit them. After parsing, Wikify picks
  values for each import and quotes the PDF text that made it pick each one. For a
  filter that allows it, Wikify adds new values. New values wait in a review list. See
  [`02-categories.md`](02-categories.md).
- **Overview tab.** The import's Activity tab becomes **Overview** and opens first. It
  shows the number strip, the import's categories and the activity timeline. The tabs
  are now Overview and Pages. See [`03-overview-tab.md`](03-overview-tab.md).

The delivery order is in [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md).

## Principles

1. **Readers start from what they need, not from where it is stored.** Home filters by
   department, campus and category, never by project first.
2. **The list of categories grows with the PDFs.** Wikify adds values where the admin
   allows it. A person keeps, merges or removes them afterwards. Review never blocks
   publishing.
3. **Every AI pick shows its reason.** Each value Wikify sets carries the page number and
   a short quote from the PDF.
4. **Set it once, change it where needed.** A project's values apply to all its imports.
   An import that sets its own values for a filter replaces the project's values for that
   filter only.

## Decisions

| # | Decision | Answer |
|---|---|---|
| D1 | Landing page | **Home** at `/home`. `/` redirects to `/home`. The sidebar lists Home, then Projects. |
| D2 | What Home lists | Wiki pages, one row per page: `Wiki Document` rows with `is_group = 0` and `is_published = 1` under the root group of a **Published** import the user can read. Drafts in review are not listed. |
| D3 | Page click | Opens the published page at `/<route>`. It is a normal link, so Ctrl or Cmd click opens a new tab. |
| D4 | Views | List is the default. Grid is the other choice. The choice is saved per browser. |
| D5 | Numbers | A strip, not cards: Pages, Documents, Projects, and one item for each filter with **Show in numbers** on (Department and Campus when seeded). With a filter on, each item shows "matching / total". |
| D6 | Filter logic | Values inside one filter are OR. Filters are AND. Search matches the page title. Filters and search live in the URL. |
| D7 | Filters are data | The admin creates filters. Seeded: Department and Campus (Wikify picks existing values only), Category and Document type (Wikify can add values). |
| D8 | Inheritance | An import takes its project's values. If the import has its own values for a filter, they replace the project's values for that filter. |
| D9 | When Wikify sorts | After sections are built and before the draft wiki is built, in the parse job. A failure logs a step error and the import carries on. |
| D10 | New AI values | Applied at once and listed for review. Keep, merge or remove. Publishing never waits for review. |
| D11 | Where admins manage filters | A **Categories** tab in the Settings dialog. |
| D12 | Import tabs | **Overview** (default) and **Pages**. `/import/<name>/activity` redirects to `overview`. `overview?spot=` links from 0.8 still redirect to `wiki` with the spot. |
| D13 | Per-page categories | Not in 1.0. A wiki page takes its import's values. See open question Q1. |
| D14 | Model | The categorize step uses `outline_model` from Wikify Settings. No new setting. |

## Open questions

| # | Question | Default if nobody answers |
|---|---|---|
| Q1 | Should Wikify tag each wiki page with its own categories, so the Hostel filter finds only the hostel chapter of the Student Handbook? | No. Pages inherit the import's values in 1.0. |
| Q2 | Should Home also list draft pages to users who can write the import? | No. Drafts stay on the import page. |
| Q3 | The Settings tab is called Categories, and one seeded filter is also called Category. Rename the seeded filter to Topic, or the tab to Filters? | Keep both names. The tab lists every filter, and Category is one of them. |

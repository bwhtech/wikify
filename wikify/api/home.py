from __future__ import annotations

import frappe
from frappe.utils import cint

from wikify.home.facets import build_facets, build_numbers
from wikify.home.groups import (
	PAGES,
	add_group_variance,
	add_options,
	build_groups,
	matches,
	parse_selection,
	resolve_by,
)
from wikify.home.pages import attach_page_values, matches_search, page_rows, readable_pages
from wikify.home.rollup import build_rollup_rows

MAX_LIMIT = 100


@frappe.whitelist()
def get_home(
	filters: dict | str | None = None,
	search: str | None = None,
	start: int = 0,
	limit: int = 50,
	by: str | None = None,
) -> dict:
	search = (search or "").strip()
	imports, pages, project_descriptions = readable_pages()
	groups = build_groups(imports)
	attach_page_values(pages, imports, groups)
	searched = [page for page in pages if matches_search(page.title, search)] if search else pages
	selection = parse_selection(frappe.parse_json(filters) or {}, groups)
	matching = [page for page in searched if matches(page, selection)]
	for group in groups:
		add_options(group, searched, selection)
	add_group_variance(groups, matching)

	resolved_by, auto_reason = resolve_by(by, matching, selection, groups, search)
	start_i = max(cint(start), 0)
	limit_i = min(cint(limit), MAX_LIMIT)

	if by is None or resolved_by == PAGES:
		page_list, pages_has_more = page_rows(matching, groups, start_i, limit_i)
	else:
		page_list, pages_has_more = [], False

	if resolved_by != PAGES:
		rollup_rows, rows_has_more, rows_total = build_rollup_rows(
			matching, resolved_by, groups, project_descriptions, start_i, limit_i
		)
	else:
		rollup_rows, rows_has_more, rows_total = [], False, len(matching)

	public_groups = [
		{key: group[key] for key in group if key not in ("filter", "labels")} for group in groups
	]
	facets = build_facets(groups, pages, matching, selection)

	return {
		"pages": page_list,
		"has_more": pages_has_more,
		"rows": rollup_rows,
		"rows_has_more": rows_has_more,
		"rows_total": rows_total,
		"resolved_by": resolved_by,
		"auto_reason": auto_reason,
		"facets": facets,
		"numbers": build_numbers(groups, imports, pages, matching),
		"groups": public_groups,
	}

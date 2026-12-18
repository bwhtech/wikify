"""Home: the published wiki pages a user can read, with filters and numbers.
See specs/1.0/01-home.md."""

from __future__ import annotations

from collections import Counter
from html import unescape

import frappe
from frappe.utils import cint, md_to_html, strip_html_tags

from wikify.categories import import_values

PROJECT = "project"
MAX_LIMIT = 100
PAGES_FROM = """from `tabSource Document` sd
	join `tabWiki Document` root on root.name = sd.wiki_root_group
	join `tabWiki Document` page on page.lft > root.lft and page.rgt < root.rgt
	where sd.name in %(sources)s and page.is_group = 0 and page.is_published = 1"""
PAGE_COUNTS = (
	"select sd.name, count(*), sum(coalesce(page.title, '') like %(search)s) "
	+ PAGES_FROM
	+ " group by sd.name"
)
PAGE_ROWS = (
	"select page.name, page.title, page.route, page.modified, page.content, sd.name as source "
	+ PAGES_FROM
	+ " and coalesce(page.title, '') like %(search)s"
	+ " order by page.modified desc, page.name asc limit %(limit)s offset %(start)s"
)


@frappe.whitelist()
def get_home(
	filters: dict | str | None = None, search: str | None = None, start: int = 0, limit: int = 50
) -> dict:
	search = (search or "").strip()
	imports = readable_imports(search)
	groups = build_groups(imports)
	set_match_values(imports, groups)
	selection = parse_selection(frappe.parse_json(filters) or {}, groups)
	matching = [imp for imp in imports if imp.pages and matches(imp, selection)]
	for group in groups:
		add_options(group, imports, selection)
	rows, has_more = page_rows(matching, groups, search, cint(start), min(cint(limit), MAX_LIMIT))
	return {
		"pages": rows,
		"has_more": has_more,
		"numbers": build_numbers(groups, imports, matching),
		"groups": [{key: group[key] for key in group if key not in ("filter", "labels")} for group in groups],
	}


def readable_imports(search: str) -> list[dict]:
	"""Published imports the user can read that have at least one published page, each
	with `total` pages and `pages` that match the search."""
	imports = frappe.get_list(
		"Wikify Import",
		filters={"status": "Published", "source_document": ["is", "set"]},
		fields=["name", "import_title", "project", "project_name", "source_document"],
		order_by="name asc",
		limit_page_length=0,
	)
	counts = page_counts([imp.source_document for imp in imports], search)
	imports = [imp for imp in imports if imp.source_document in counts]
	values = import_values([imp.name for imp in imports])
	for imp in imports:
		imp.total, imp.pages = counts[imp.source_document]
		imp["values"] = {**values.get(imp.name, {}), PROJECT: [imp.project]}
	return imports


def page_counts(sources: list[str], search: str) -> dict[str, tuple[int, int]]:
	if not sources:
		return {}
	rows = frappe.db.sql(
		PAGE_COUNTS,
		{"sources": tuple(sources), "search": like(search)},
	)
	return {source: (cint(total), cint(matched)) for source, total, matched in rows}


def like(search: str) -> str:
	escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
	return f"%{escaped}%"


def build_groups(imports: list[dict]) -> list[dict]:
	projects = {imp.project: imp.project_name or imp.project for imp in imports}
	groups = [
		{
			"key": PROJECT,
			"label": "Project",
			"plural_label": "Projects",
			"icon": "lucide-folder",
			"filter": PROJECT,
			"labels": projects,
		}
	]
	values = frappe.get_all("Wikify Category", fields=["name", "label", "filter"])
	for row in frappe.get_all(
		"Wikify Filter",
		fields=[
			"name",
			"label",
			"plural_label",
			"icon",
			"show_in_list",
			"show_in_numbers",
			"empty_label",
			"empty_means_all",
		],
		order_by="sort_order asc, label asc",
	):
		groups.append(
			{
				**row,
				"key": frappe.scrub(row.name),
				"plural_label": row.plural_label or f"{row.label}s",
				"filter": row.name,
				"labels": {value.name: value.label for value in values if value.filter == row.name},
			}
		)
	return groups


def set_match_values(imports: list[dict], groups: list[dict]) -> None:
	"""The values each import matches: the ones it holds, or every value of an
	`empty_means_all` filter it holds none of."""
	for imp in imports:
		imp.match_values = {
			group["filter"]: imp["values"].get(group["filter"])
			or (list(group["labels"]) if group.get("empty_means_all") else [])
			for group in groups
		}


def parse_selection(filters: dict, groups: list[dict]) -> dict[str, set[str]]:
	"""{filter: picked values}, keeping only known groups and values."""
	selection = {}
	for group in groups:
		picked = filters.get(group["key"]) or []
		picked = {picked} if isinstance(picked, str) else set(picked)
		if picked := picked & set(group["labels"]):
			selection[group["filter"]] = picked
	return selection


def matches(imp: dict, selection: dict[str, set[str]], skip: str | None = None) -> bool:
	return all(
		picked & set(imp.match_values[filter_name])
		for filter_name, picked in selection.items()
		if filter_name != skip
	)


def add_options(group: dict, imports: list[dict], selection: dict) -> None:
	"""Each option's count is the pages that would match with only that value picked in
	this group and every other group unchanged."""
	counts = Counter()
	for imp in imports:
		if imp.pages and matches(imp, selection, skip=group["filter"]):
			for value in imp.match_values[group["filter"]]:
				counts[value] += imp.pages
	options = [
		{"name": name, "label": label, "count": counts[name]} for name, label in group["labels"].items()
	]
	group["options"] = sorted(options, key=lambda option: (-option["count"], option["label"].casefold()))
	group["selected"] = sorted(selection.get(group["filter"], []))


def build_numbers(groups: list[dict], imports: list[dict], matching: list[dict]) -> list[dict]:
	documents = Counter()
	for imp in matching:
		documents[imp.import_title] += imp.pages
	numbers = [
		number("pages", "Pages", sum(imp.pages for imp in matching), sum(imp.total for imp in imports)),
		number("documents", "Documents", len(matching), len(imports), documents),
	]
	for group in groups:
		if group["key"] != PROJECT and not group.get("show_in_numbers"):
			continue
		tally = Counter()
		for imp in matching:
			for value in imp["values"].get(group["filter"], []):
				tally[group["labels"][value]] += imp.pages
		numbers.append(number(group["key"], group["plural_label"], len(tally), len(group["labels"]), tally))
	return numbers


def number(key: str, label: str, value: int, total: int, tally: Counter | None = None) -> dict:
	top = tally.most_common(1) if tally else []
	return {
		"key": key,
		"label": label,
		"value": value,
		"total": total,
		"top": {"label": top[0][0], "count": top[0][1]} if top else None,
	}


def page_rows(
	matching: list[dict], groups: list[dict], search: str, start: int, limit: int
) -> tuple[list[dict], bool]:
	if not matching or limit < 1:
		return [], False
	by_source = {imp.source_document: imp for imp in matching}
	rows = frappe.db.sql(
		PAGE_ROWS,
		{"sources": tuple(by_source), "search": like(search), "limit": limit + 1, "start": max(start, 0)},
		as_dict=True,
	)
	pages = []
	for row in rows[:limit]:
		imp = by_source[row.source]
		pages.append(
			{
				"name": row.name,
				"title": row.title,
				"route": row.route,
				"modified": row.modified,
				"excerpt": excerpt(row.content),
				"import": {"name": imp.name, "title": imp.import_title, "project": imp.project},
				"values": {
					group["key"]: [
						{"name": value, "label": group["labels"][value]}
						for value in imp["values"].get(group["filter"], [])
					]
					for group in groups[1:]
				},
			}
		)
	return pages, len(rows) > limit


def excerpt(markdown: str | None) -> str:
	text = unescape(strip_html_tags(md_to_html((markdown or "")[:1000]) or ""))
	return " ".join(text.split())[:200]

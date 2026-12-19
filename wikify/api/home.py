"""Home: the published wiki pages a user can read, with filters and numbers.
See specs/1.0/01-home.md."""

from __future__ import annotations

from collections import Counter
from html import unescape

import frappe
from frappe.utils import cint, md_to_html, strip_html_tags

from wikify.categories import DOCUMENT_LEVEL, PAGE_LEVEL, SECTION, get_values

PROJECT = "project"
MAX_LIMIT = 100
PUBLISHED_PAGES = """select page.name, page.title, page.route, page.parent_wiki_document,
	page.modified, sd.name as source
	from `tabSource Document` sd
	join `tabWiki Document` root on root.name = sd.wiki_root_group
	join `tabWiki Document` page on page.lft > root.lft and page.rgt < root.rgt
	where sd.name in %(sources)s and page.is_group = 0 and page.is_published = 1
	order by page.modified desc, page.name asc"""


@frappe.whitelist()
def get_home(
	filters: dict | str | None = None, search: str | None = None, start: int = 0, limit: int = 50
) -> dict:
	search = (search or "").strip()
	imports, pages = readable_pages()
	groups = build_groups(imports)
	attach_page_values(pages, imports, groups)
	searched = [page for page in pages if matches_search(page.title, search)] if search else pages
	selection = parse_selection(frappe.parse_json(filters) or {}, groups)
	matching = [page for page in searched if matches(page, selection)]
	for group in groups:
		add_options(group, searched, selection)
	rows, has_more = page_rows(matching, groups, cint(start), min(cint(limit), MAX_LIMIT))
	return {
		"pages": rows,
		"has_more": has_more,
		"numbers": build_numbers(groups, imports, pages, matching),
		"groups": [{key: group[key] for key in group if key not in ("filter", "labels")} for group in groups],
	}


def readable_pages() -> tuple[list[dict], list[dict]]:
	"""Published imports the user can read that have at least one published page, and
	the lightweight published page rows under them."""
	imports = frappe.get_list(
		"Wikify Import",
		filters={"status": "Published", "source_document": ["is", "set"]},
		fields=["name", "import_title", "project", "project_name", "source_document"],
		order_by="name asc",
		limit_page_length=0,
	)
	sources = [imp.source_document for imp in imports]
	if not sources:
		return [], []
	pages = frappe.db.sql(PUBLISHED_PAGES, {"sources": tuple(sources)}, as_dict=True)
	if not pages:
		return [], []
	by_source = {imp.source_document: imp for imp in imports}
	active_sources = {page.source for page in pages}
	imports = [imp for imp in imports if imp.source_document in active_sources]
	values = get_values([imp.name for imp in imports])
	for imp in imports:
		imp["values"] = {**values.get(imp.name, {}), PROJECT: [imp.project]}
	for page in pages:
		page.imp = by_source[page.source]
	return imports, pages


def attach_page_values(pages: list[dict], imports: list[dict], groups: list[dict]) -> None:
	"""Attach document-level values (from the import) and page-level values (from the
	Source Section), plus `match_values` honoring `empty_means_all`."""
	if not pages:
		return
	page_filters = {group["filter"] for group in groups if group.get("level") == PAGE_LEVEL}
	section_values: dict[str, dict[str, list[str]]] = {}
	by_page: dict[str, str] = {}
	if page_filters:
		by_page = section_by_page([imp.source_document for imp in imports], pages)
		if by_page:
			section_values = get_values(list(set(by_page.values())), SECTION)

	for page in pages:
		sec_vals = section_values.get(by_page.get(page.name, ""), {})
		combined = {
			**page.imp["values"],
			**{filter_name: sec_vals.get(filter_name, []) for filter_name in page_filters},
		}
		page["values"] = {
			group["filter"]: [
				value for value in combined.get(group["filter"], []) if value in group["labels"]
			]
			for group in groups
		}
		page.match_values = {
			group["filter"]: page["values"][group["filter"]]
			or (list(group["labels"]) if group.get("empty_means_all") else [])
			for group in groups
		}


def section_by_page(sources: list[str], pages: list[dict]) -> dict[str, str]:
	"""Map each published Wiki Document name to the Source Section whose text it shows."""
	sections = frappe.get_all(
		SECTION,
		filters={"source_document": ["in", sources]},
		fields=["name", "wiki_document", "is_group"],
	)
	leaf_by_wiki: dict[str, str] = {}
	group_by_wiki: dict[str, str] = {}
	for section in sections:
		if not section.wiki_document:
			continue
		if section.is_group:
			group_by_wiki[section.wiki_document] = section.name
		else:
			leaf_by_wiki[section.wiki_document] = section.name
	mapping: dict[str, str] = {}
	for page in pages:
		if section_name := leaf_by_wiki.get(page.name):
			mapping[page.name] = section_name
		elif (
			page.parent_wiki_document
			and (group_section := group_by_wiki.get(page.parent_wiki_document))
			and (page.route or "").endswith(f"-{group_section}")
		):
			mapping[page.name] = group_section
	return mapping


def matches_search(title: str | None, search: str) -> bool:
	return search.casefold() in (title or "").casefold()


def build_groups(imports: list[dict]) -> list[dict]:
	projects = {imp.project: imp.project_name or imp.project for imp in imports}
	groups = [
		{
			"key": PROJECT,
			"label": "Project",
			"plural_label": "Projects",
			"icon": "lucide-folder",
			"level": DOCUMENT_LEVEL,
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
			"level",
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
				"level": row.level or DOCUMENT_LEVEL,
				"key": frappe.scrub(row.name),
				"plural_label": row.plural_label or f"{row.label}s",
				"filter": row.name,
				"labels": {value.name: value.label for value in values if value.filter == row.name},
			}
		)
	return groups


def parse_selection(filters: dict, groups: list[dict]) -> dict[str, set[str]]:
	"""{filter: picked values}, keeping only known groups and values."""
	selection = {}
	for group in groups:
		picked = filters.get(group["key"]) or []
		picked = {picked} if isinstance(picked, str) else set(picked)
		if picked := picked & set(group["labels"]):
			selection[group["filter"]] = picked
	return selection


def matches(page: dict, selection: dict[str, set[str]], skip: str | None = None) -> bool:
	return all(
		picked & set(page.match_values[filter_name])
		for filter_name, picked in selection.items()
		if filter_name != skip
	)


def add_options(group: dict, pages: list[dict], selection: dict) -> None:
	"""Each option's count is the pages that would match with only that value picked in
	this group and every other group unchanged."""
	counts = Counter()
	for page in pages:
		if matches(page, selection, skip=group["filter"]):
			for value in page.match_values[group["filter"]]:
				counts[value] += 1
	options = [
		{"name": name, "label": label, "count": counts[name]} for name, label in group["labels"].items()
	]
	group["options"] = sorted(options, key=lambda option: (-option["count"], option["label"].casefold()))
	group["selected"] = sorted(selection.get(group["filter"], []))


def build_numbers(
	groups: list[dict], imports: list[dict], pages: list[dict], matching: list[dict]
) -> list[dict]:
	documents = Counter()
	for page in matching:
		documents[page.imp.import_title] += 1
	matching_imports = {page.imp.name for page in matching}
	numbers = [
		number("pages", "Pages", len(matching), len(pages)),
		number("documents", "Documents", len(matching_imports), len(imports), documents),
	]
	for group in groups:
		if group["key"] != PROJECT and not group.get("show_in_numbers"):
			continue
		tally = Counter()
		for page in matching:
			for value in page["values"].get(group["filter"], []):
				tally[group["labels"][value]] += 1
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


def page_rows(matching: list[dict], groups: list[dict], start: int, limit: int) -> tuple[list[dict], bool]:
	start = max(start, 0)
	if not matching or limit < 1:
		return [], False
	window = matching[start : start + limit]
	has_more = len(matching) > start + limit
	if not window:
		return [], False
	contents = dict(
		frappe.get_all(
			"Wiki Document",
			filters={"name": ["in", [row.name for row in window]]},
			fields=["name", "content"],
			as_list=True,
		)
	)
	pages = []
	for row in window:
		imp = row.imp
		pages.append(
			{
				"name": row.name,
				"title": row.title,
				"route": row.route,
				"modified": row.modified,
				"excerpt": excerpt(contents.get(row.name)),
				"import": {"name": imp.name, "title": imp.import_title, "project": imp.project},
				"values": {
					group["key"]: [
						{"name": value, "label": group["labels"][value]}
						for value in row["values"].get(group["filter"], [])
					]
					for group in groups[1:]
				},
			}
		)
	return pages, has_more


def excerpt(markdown: str | None) -> str:
	text = unescape(strip_html_tags(md_to_html((markdown or "")[:1000]) or ""))
	return " ".join(text.split())[:200]

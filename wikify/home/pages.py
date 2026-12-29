"""The published wiki pages the user can read."""

from __future__ import annotations

from html import unescape

import frappe
from frappe.utils import md_to_html, strip_html_tags

from wikify.categories import PAGE_LEVEL, SECTION, get_values
from wikify.home.groups import DOCUMENT, PROJECT, STRUCTURAL_KEYS

PUBLISHED_PAGES = """select page.name, page.title, page.route, page.parent_wiki_document,
	page.modified, sd.name as source
	from `tabSource Document` sd
	join `tabWiki Document` root on root.name = sd.wiki_root_group
	join `tabWiki Document` page on page.lft > root.lft and page.rgt < root.rgt
	where sd.name in %(sources)s and page.is_group = 0 and page.is_published = 1
	order by page.modified desc, page.name asc"""


def readable_pages() -> tuple[list[dict], list[dict], dict[str, str]]:
	imports = frappe.get_list(
		"Wikify Import",
		filters={"status": "Published", "source_document": ["is", "set"]},
		fields=["name", "import_title", "project", "project_name", "source_document"],
		order_by="name asc",
		limit_page_length=0,
	)
	sources = [imp.source_document for imp in imports]
	if not sources:
		return [], [], {}
	pages = frappe.db.sql(PUBLISHED_PAGES, {"sources": tuple(sources)}, as_dict=True)
	if not pages:
		return [], [], {}
	by_source = {imp.source_document: imp for imp in imports}
	active_sources = {page.source for page in pages}
	imports = [imp for imp in imports if imp.source_document in active_sources]
	values = get_values([imp.name for imp in imports])
	for imp in imports:
		imp["values"] = {
			**values.get(imp.name, {}),
			PROJECT: [imp.project],
			DOCUMENT: [imp.name],
		}
	for page in pages:
		page.imp = by_source[page.source]

	project_names = list({imp.project for imp in imports if imp.project})
	descriptions = (
		dict(
			frappe.get_all(
				"Wikify Project",
				filters={"name": ["in", project_names]},
				fields=["name", "description"],
				as_list=True,
			)
		)
		if project_names
		else {}
	)
	return imports, pages, {name: (desc or "").strip() for name, desc in descriptions.items()}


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
		page.section = by_page.get(page.name)
		sec_vals = section_values.get(page.section or "", {})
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
	filter_groups = [group for group in groups if group["key"] not in STRUCTURAL_KEYS]
	can_write_import = {
		imp_name: _can_write_import(imp_name) for imp_name in {row.imp.name for row in window}
	}
	pages = []
	for row in window:
		imp = row.imp
		section = getattr(row, "section", None)
		pages.append(
			{
				"name": row.name,
				"title": row.title,
				"route": row.route,
				"modified": row.modified,
				"section": section,
				"can_write": bool(section and can_write_import.get(imp.name)),
				"excerpt": excerpt(contents.get(row.name)),
				"import": {"name": imp.name, "title": imp.import_title, "project": imp.project},
				"values": {
					group["key"]: [
						{"name": value, "label": group["labels"][value]}
						for value in row["values"].get(group["filter"], [])
					]
					for group in filter_groups
				},
			}
		)
	return pages, has_more


def _can_write_import(import_name: str) -> bool:
	return bool(frappe.has_permission("Wikify Import", "write", doc=import_name))


def excerpt(markdown: str | None) -> str:
	text = unescape(strip_html_tags(md_to_html((markdown or "")[:1000]) or ""))
	return " ".join(text.split())[:200]

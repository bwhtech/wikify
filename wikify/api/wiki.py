"""The Pages tab: one draft wiki page rendered with the Wiki app's own renderer."""

from __future__ import annotations

import frappe
from wiki.wiki.markdown import render_markdown

from wikify import categories


@frappe.whitelist()
def render_wiki_page(wiki_document: str) -> dict:
	"""One page of an import's wiki, rendered the way the Wiki app renders it."""
	doc = frappe.get_doc("Wiki Document", wiki_document)
	doc.check_permission("read")
	section = _section_shown_on(doc)
	editable_section = section if section and not doc.is_group else None
	return {
		"name": doc.name,
		"title": doc.title,
		"route": doc.route,
		"html": render_markdown(doc.content or ""),
		"page_start": section and section.page_start,
		"page_end": section and section.page_end,
		"section": editable_section and editable_section.name,
		"tags": categories.get_values([editable_section.name], categories.SECTION).get(
			editable_section.name, {}
		)
		if editable_section
		else {},
		"can_write": _can_write_section(editable_section) if editable_section else False,
	}


@frappe.whitelist(methods=["GET"])
def get_space_tags(wiki_space: str) -> dict[str, list[dict]]:
	"""Map each Wiki Document in `wiki_space` to its section's page-level tag labels,
	scoped to the imports the current user can read."""
	space = frappe.get_doc("Wiki Space", wiki_space)
	space.check_permission("read")
	sources = frappe.get_all("Source Document", filters={"wiki_space": wiki_space}, pluck="name")
	if not sources:
		return {}
	readable_sources = frappe.get_list(
		categories.IMPORT,
		filters={"source_document": ["in", sources]},
		pluck="source_document",
		limit_page_length=0,
	)
	if not readable_sources:
		if not frappe.has_permission("Source Document", "read"):
			frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
		return {}
	page_filters = frappe.get_all(
		"Wikify Filter",
		filters={"level": categories.PAGE_LEVEL},
		pluck="name",
		order_by="sort_order asc, label asc",
	)
	if not page_filters:
		return {}
	# Check non-empty markdown in SQL so we never load full section text for the tree.
	sections = frappe.db.sql(
		"""select name, wiki_document, is_group,
		(trim(coalesce(markdown, '')) != '') as has_body
		from `tabSource Section`
		where source_document in %(sources)s
		and wiki_document is not null and wiki_document != ''""",
		{"sources": tuple(readable_sources)},
		as_dict=True,
	)
	if not sections:
		return {}
	pages_by_section = _content_pages_light(sections)
	values_by_section = categories.get_values(list(pages_by_section), categories.SECTION)
	labels = dict(
		frappe.get_all(
			"Wikify Category",
			filters={"filter": ["in", page_filters]},
			fields=["name", "label"],
			as_list=True,
		)
	)
	result: dict[str, list[dict]] = {}
	for section_name, wiki_doc in pages_by_section.items():
		section_vals = values_by_section.get(section_name, {})
		tags = [
			{"name": cat_name, "label": labels[cat_name], "filter": filter_name}
			for filter_name in page_filters
			for cat_name in section_vals.get(filter_name, [])
			if cat_name in labels
		]
		if tags:
			result[wiki_doc] = tags
	return result


def _content_pages_light(sections: list[dict]) -> dict[str, str]:
	"""Like `store.wiki_content_pages`, using `has_body` instead of loading full markdown."""
	own_body = {s.wiki_document: s.name for s in sections if s.is_group and s.has_body}
	pages = {s.name: s.wiki_document for s in sections if not s.is_group}
	if own_body:
		overviews = frappe.get_all(
			"Wiki Document",
			filters={"parent_wiki_document": ["in", list(own_body)], "is_group": 0},
			fields=["name", "parent_wiki_document", "route"],
		)
		for doc in overviews:
			section = own_body[doc.parent_wiki_document]
			if (doc.route or "").endswith(f"-{section}"):
				pages[section] = doc.name
	return pages


def _section_shown_on(doc) -> dict | None:
	"""The Source Section whose text the page shows. A group's own text sits on an
	Overview child page, whose route ends in the section name."""
	fields = ["name", "source_document", "page_start", "page_end"]
	section = frappe.db.get_value("Source Section", {"wiki_document": doc.name}, fields, as_dict=True)
	if section or doc.is_group or not doc.parent_wiki_document:
		return section
	group = frappe.db.get_value(
		"Source Section", {"wiki_document": doc.parent_wiki_document}, fields, as_dict=True
	)
	return group if group and doc.route.endswith(f"-{group.name}") else None


def _can_write_section(section: dict) -> bool:
	import_name = frappe.db.get_value(categories.IMPORT, {"source_document": section.source_document}, "name")
	if import_name:
		return bool(frappe.has_permission(categories.IMPORT, "write", doc=import_name))
	return bool(frappe.has_permission(categories.SECTION, "write", doc=section.name))

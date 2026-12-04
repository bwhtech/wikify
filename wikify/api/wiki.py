"""The Pages tab: one draft wiki page rendered with the Wiki app's own renderer."""

from __future__ import annotations

import frappe
from wiki.wiki.markdown import render_markdown


@frappe.whitelist()
def render_wiki_page(wiki_document: str) -> dict:
	"""One page of an import's wiki, rendered the way the Wiki app renders it."""
	doc = frappe.get_doc("Wiki Document", wiki_document)
	doc.check_permission("read")
	section = _section_shown_on(doc)
	return {
		"name": doc.name,
		"title": doc.title,
		"route": doc.route,
		"html": render_markdown(doc.content or ""),
		"section_type": section
		and section.section_type
		and frappe.db.get_value("Section Type", section.section_type, "label"),
		"page_start": section and section.page_start,
		"page_end": section and section.page_end,
	}


def _section_shown_on(doc) -> dict | None:
	"""The Source Section whose text the page shows. A group's own text sits on an
	Overview child page, whose route ends in the section name."""
	fields = ["name", "section_type", "page_start", "page_end"]
	section = frappe.db.get_value("Source Section", {"wiki_document": doc.name}, fields, as_dict=True)
	if section or doc.is_group or not doc.parent_wiki_document:
		return section
	group = frappe.db.get_value(
		"Source Section", {"wiki_document": doc.parent_wiki_document}, fields, as_dict=True
	)
	return group if group and doc.route.endswith(f"-{group.name}") else None

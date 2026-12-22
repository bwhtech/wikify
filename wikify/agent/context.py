from __future__ import annotations

from dataclasses import dataclass, field

import frappe
from frappe import _

from wikify.api.permission import can_read, can_read_wiki_page
from wikify.roles import can_manage_wikify

_BODY_LIMIT = 4000


@dataclass
class Ctx:
	session: str
	user: str
	project: str | None = None
	source_document: str | None = None
	attachments: list[dict] = field(default_factory=list)
	approved: set[str] = field(default_factory=set)

	def default_document(self, explicit: str | None = None) -> str | None:
		if explicit and frappe.db.exists("Source Document", explicit):
			return explicit
		return self.source_document

	def default_project(self, explicit: str | None = None) -> str | None:
		if not explicit:
			return self.project
		if not frappe.has_permission("Wikify Project", ptype="read"):
			return self.project
		matched = frappe.get_list(
			"Wikify Project",
			or_filters={"name": explicit, "project_name": explicit},
			pluck="name",
			limit=1,
		)
		return matched[0] if matched else self.project

	def default_import(self, explicit: str | None = None) -> str | None:
		source_document = self.default_document(explicit)
		if not source_document:
			return None
		return frappe.db.get_value("Wikify Import", {"source_document": source_document}, "name")


@dataclass
class ResolvedContext:
	project: str | None = None
	source_document: str | None = None
	project_context: str = ""
	block: str = ""


def _truncate(text: str) -> str:
	text = text or ""
	return (
		text
		if len(text) <= _BODY_LIMIT
		else text[:_BODY_LIMIT] + "\n… (truncated — use read_* tools for more)"
	)


def _tree_outline(source_document: str) -> str:
	from wikify.agent.tools.wiki import render_wiki_tree

	return f"Draft wiki:\n{render_wiki_tree(source_document)}"


def resolve_attachments(attachments: list[dict] | None) -> ResolvedContext:  # noqa: C901
	resolved = ResolvedContext()
	if not attachments:
		return resolved

	attachments = [att for att in attachments if _is_readable(att)]
	sections: list[str] = []

	wiki_page_names = [
		att.get("name") for att in attachments if att.get("type") == "wiki_page" and att.get("name")
	]
	for att in attachments:
		atype = att.get("type")
		name = att.get("name")
		if not name:
			continue
		if atype == "project":
			block = _render_project(name)
			if block:
				resolved.project = resolved.project or name
				sections.append(block)
		elif atype == "document":
			block = _render_document(name)
			if block:
				resolved.source_document = resolved.source_document or name
				sections.append(block)
		elif atype == "page":
			block, sd = _render_page(name)
			if block:
				resolved.source_document = resolved.source_document or sd
				sections.append(block)
		elif atype == "wiki_page" and len(wiki_page_names) == 1:
			block, sd = _render_wiki_page(name)
			if block:
				resolved.source_document = resolved.source_document or sd
				sections.append(block)

	if len(wiki_page_names) > 1:
		block, sd = _render_selected_wiki_pages(wiki_page_names)
		if block:
			resolved.source_document = resolved.source_document or sd
			sections.append(block)

	for att in attachments:
		if att.get("type") == "spot" and att.get("name"):
			shown = {a.get("name") for a in attachments if a.get("type") == "wiki_page"}
			sections.append(_render_spot(att["name"], resolved.source_document, shown))

	if not resolved.project and resolved.source_document:
		resolved.project = frappe.db.get_value("Source Document", resolved.source_document, "project")

	if resolved.project:
		resolved.project_context = (
			frappe.db.get_value("Wikify Project", resolved.project, "context_prompt") or ""
		)

	sections = [s for s in sections if s]
	if sections:
		resolved.block = (
			"The user is currently looking at the following (attached context). Use it to "
			"answer without asking for ids; pull more detail with the read_* tools as needed.\n\n"
			+ "\n\n".join(sections)
		)
	return resolved


def describe_view(
	project: str | None = None,
	document: str | None = None,
	pdf_page: int | None = None,
	wiki_page: str | None = None,
	spot: str | None = None,
) -> str:
	"""What the user has open in Wikify, as text for the model. The ids come from the browser, so
	one that is gone or not readable is left out."""
	document = document if frappe.db.exists("Source Document", document or "") else None
	project = project or frappe.db.get_value("Source Document", document or "", "project")
	project = project if frappe.db.exists("Wikify Project", project or "") else None
	if not can_read(project, document):
		project = document = None
	wiki_page = wiki_page if frappe.db.exists("Wiki Document", wiki_page or "") else None
	if wiki_page and not can_read_wiki_page(wiki_page):
		wiki_page = None

	sections = [
		_render_project(project) if project else "",
		_render_rules(project) if project else "",
		_render_open_document(document) if document else "",
		_render_open_pdf_page(document, pdf_page) if document and pdf_page else "",
		_render_wiki_page(wiki_page)[0] if wiki_page else "",
		_render_spot(spot, document, {wiki_page}) if document and spot else "",
	]
	sections = [section for section in sections if section]
	if not sections:
		return _("The user has no project or document open in Wikify.")
	if not frappe.has_permission("Wikify Import", "write"):
		sections.append(_("The user can read this but not change it."))
	return "\n\n".join(sections)


def _render_rules(project: str) -> str:
	rules = (frappe.db.get_value("Wikify Project", project, "context_prompt") or "").strip()
	return f"## Project rules to follow\n{rules}" if rules else ""


def _render_open_document(name: str) -> str:
	title, page_count = frappe.db.get_value("Source Document", name, ["title", "page_count"])
	status = frappe.db.get_value("Wikify Import", {"source_document": name}, "status")
	return f"## Document: {title or name} `{name}`\nStatus: {status}. PDF pages: {page_count or 'unknown'}."


def _render_open_pdf_page(document: str, page_no: int) -> str:
	page = frappe.db.get_value("Source Page", {"source_document": document, "page_no": page_no})
	return _render_page(page)[0] if page else ""


def _is_readable(attachment: dict) -> bool:
	kind, name = attachment.get("type"), attachment.get("name")
	doctype = {
		"project": "Wikify Project",
		"document": "Source Document",
		"page": "Source Page",
		"wiki_page": "Wiki Document",
	}.get(kind)
	if not doctype or not name or not frappe.db.exists(doctype, name):
		return True
	if kind == "wiki_page":
		return can_read_wiki_page(name)
	if kind == "project":
		return can_read(name)
	return can_read(
		None, name if kind == "document" else frappe.db.get_value(doctype, name, "source_document")
	)


def _render_project(name: str) -> str:
	row = frappe.db.get_value("Wikify Project", name, ["project_name", "description"], as_dict=True)
	if not row:
		return ""
	lines = [f"## Project: {row.project_name or name}"]
	if row.description:
		lines.append(row.description)
	return "\n".join(lines)


def _render_document(name: str) -> str:
	title = frappe.db.get_value("Source Document", name, "title")
	if title is None:
		return ""
	outline = _tree_outline(name)
	return f"## Document: {title or name} `{name}`\n{outline}"


def _render_page(name: str) -> tuple[str, str | None]:
	row = frappe.db.get_value(
		"Source Page",
		name,
		["source_document", "page_no", "verdict", "canonical_markdown", "baseline_markdown"],
		as_dict=True,
	)
	if not row:
		return "", None
	body = row.canonical_markdown or row.baseline_markdown or "(no markdown yet)"
	header = f"## PDF page {row.page_no} of {row.source_document} (verdict: {row.verdict or '—'})"
	return f"{header}\n{_truncate(body)}", row.source_document


def _render_wiki_page(name: str) -> tuple[str, str | None]:
	from wikify.agent.tools.wiki import describe_wiki_page, document_of_page

	if not frappe.db.exists("Wiki Document", name):
		return "", None
	return f"## Wiki page `{name}`\n{_truncate(describe_wiki_page(name))}", document_of_page(name)


def _render_selected_wiki_pages(names: list[str]) -> tuple[str, str | None]:
	from wikify.agent.tools.wiki import _tag_labels_for_wiki_docs, document_of_page

	unique = list(dict.fromkeys(names))
	docs = {
		row.name: row
		for row in frappe.get_all(
			"Wiki Document",
			filters={"name": ["in", unique]},
			fields=["name", "title", "route", "is_group"],
		)
	}
	if not docs:
		return "", None
	tag_map = _tag_labels_for_wiki_docs([n for n in unique if n in docs and not docs[n].is_group])
	if can_manage_wikify():
		hint = (
			"Use `read_wiki_page` to read any page's full text, or act on all of them directly with "
			"`edit_page_tags`, `bulk_edit_wiki_pages`, `bulk_move_wiki_pages`, or `bulk_delete_wiki_pages`."
		)
	else:
		hint = "Use `read_wiki_page` to read any page's full text."
	lines = [f"## Selected wiki pages ({len(docs)})", hint]
	first_sd: str | None = None
	for name in unique:
		doc = docs.get(name)
		if not doc:
			continue
		if not first_sd:
			first_sd = document_of_page(name)
		kind = " (group)" if doc.is_group else ""
		doc_tags = tag_map.get(name)
		tags_text = f" (tags: {', '.join(doc_tags)})" if doc_tags else ""
		lines.append(f"- {doc.title}{kind}{tags_text} `{doc.name}`")
	return "\n".join(lines), first_sd


def _render_spot(issue_id: str, source_document: str | None, shown: set) -> str:
	from wikify.agent.tools.wiki import describe_wiki_page
	from wikify.engine.review.queue import ReviewQueue

	found = source_document and ReviewQueue(source_document).find(issue_id)
	if not found:
		return ""
	target = found["target"]
	if (page := target.get("wiki_document")) and not can_read_wiki_page(page):
		return ""
	lines = [f"## Review spot to fix: {found['title']}", found["reason"]]
	if pages := found["pages"]:
		lines.append(f"PDF pages: {pages[0]}-{pages[-1]}." if len(pages) > 1 else f"PDF page: {pages[0]}.")
	if wiki_document := target.get("wiki_document"):
		lines.append(
			f"On wiki page `{wiki_document}` attached above."
			if wiki_document in shown
			else _truncate(describe_wiki_page(wiki_document))
		)
	return "\n".join(lines)

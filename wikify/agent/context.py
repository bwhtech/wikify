from __future__ import annotations

import frappe
from frappe import _

from wikify.agent.tools.documents import describe_values
from wikify.agent.tools.lookup import as_document_text
from wikify.api.permission import can_read, can_read_wiki_page
from wikify.categories import IMPORT, PROJECT

_BODY_LIMIT = 4000


def _truncate(text: str) -> str:
	text = text or ""
	return (
		text
		if len(text) <= _BODY_LIMIT
		else text[:_BODY_LIMIT] + "\n… (truncated — use read_* tools for more)"
	)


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
		_render_wiki_page(wiki_page) if wiki_page else "",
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
	lines = [f"## Document: {title or name} `{name}`"]
	found = frappe.db.get_value(IMPORT, {"source_document": name}, ["name", "status"], as_dict=True)
	if found:
		lines.append(f"Status: {found.status}.")
	lines.append(f"PDF pages: {page_count or 'unknown'}.")
	if found and (values := describe_values([found.name], IMPORT)[found.name]):
		lines.append(f"Filter values: {values}")
	return "\n".join(lines)


def _render_open_pdf_page(document: str, page_no: int) -> str:
	page = frappe.db.get_value("Source Page", {"source_document": document, "page_no": page_no})
	return _render_page(page) if page else ""


def _render_project(name: str) -> str:
	row = frappe.db.get_value("Wikify Project", name, ["project_name", "description"], as_dict=True)
	if not row:
		return ""
	lines = [f"## Project: {row.project_name or name} `{name}`"]
	if row.description:
		lines.append(row.description)
	if defaults := describe_values([name], PROJECT)[name]:
		lines.append(f"Defaults for new documents: {defaults}")
	return "\n".join(lines)


def _render_page(name: str) -> str:
	row = frappe.db.get_value(
		"Source Page",
		name,
		["source_document", "page_no", "verdict", "canonical_markdown", "baseline_markdown"],
		as_dict=True,
	)
	body = row.canonical_markdown or row.baseline_markdown or "(no markdown yet)"
	header = f"## PDF page {row.page_no} of {row.source_document} (verdict: {row.verdict or '—'})"
	return f"{header}\n{as_document_text(_truncate(body))}"


def _render_wiki_page(name: str) -> str:
	from wikify.agent.tools.wiki import describe_wiki_page

	return f"## Wiki page `{name}`\n{describe_wiki_page(name, _BODY_LIMIT)}"


def _render_spot(issue_id: str, source_document: str | None, shown: set) -> str:
	from wikify.agent.tools.review import describe_spot
	from wikify.agent.tools.wiki import describe_wiki_page
	from wikify.engine.review.queue import ReviewQueue

	queue = source_document and ReviewQueue(source_document)
	found = queue and queue.find(issue_id)
	if not found:
		return ""
	wiki_document = found["target"].get("wiki_document")
	if wiki_document and not can_read_wiki_page(wiki_document):
		return ""
	block = f"## Review spot to fix: {describe_spot(queue, found)}"
	if not wiki_document:
		return block
	if wiki_document in shown:
		return f"{block}\nOn wiki page `{wiki_document}` shown above."
	return f"{block}\n{describe_wiki_page(wiki_document, _BODY_LIMIT)}"

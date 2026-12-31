"""Setup and teardown for the Playwright suite in `frontend/e2e`. Whitelisted, but only
callable on a developer-mode site by a System Manager."""

from __future__ import annotations

import frappe
from frappe import _

COPIED_DOCUMENT_FIELDS = ("pdf", "page_count", "parser_used", "mean_score", "canonical_mean", "llm_cost")
SKIPPED_FIELDS = {"name", "creation", "modified", "modified_by", "owner", "idx", "docstatus"}


def assert_allowed() -> None:
	if not frappe.conf.developer_mode:
		frappe.throw(_("The e2e helpers run only on a developer-mode site."), frappe.PermissionError)
	frappe.only_for("System Manager")


@frappe.whitelist(methods=["POST"])
def clone_import(source_import: str, title: str, project: str) -> dict:
	"""A copy of a parsed import with its own draft wiki, so a spec can change it freely.
	Pages, sections and references are copied as rows; the draft is built the way the
	parse job builds it."""
	from wikify.jobs.generate import build_draft

	assert_allowed()
	source = frappe.get_doc("Wikify Import", source_import)
	original = frappe.get_doc("Source Document", source.source_document)
	document = frappe.get_doc(
		{
			"doctype": "Source Document",
			"title": title,
			"project": project,
			**{field: original.get(field) for field in COPIED_DOCUMENT_FIELDS},
		}
	).insert(ignore_permissions=True)

	copy_rows("Source Page", original.name, document.name)
	sections = copy_rows("Source Section", original.name, document.name, order_by="lft asc")
	copy_rows("Section Reference", original.name, document.name, renamed=sections)

	imp = frappe.get_doc(
		{
			"doctype": "Wikify Import",
			"import_title": title,
			"project": project,
			"pdf": source.pdf,
			"page_count": source.page_count,
			"status": "Processing",
			"stage_label": "Building wiki",
			"source_document": document.name,
		}
	).insert(ignore_permissions=True)
	document.db_set("import", imp.name)
	build_draft(imp)
	imp.db_set({"status": "In Review", "stage_label": "Ready for review", "stage_progress": 100})
	return {"import": imp.name, "source_document": document.name, "wiki_space": imp.wiki_space}


def copy_rows(
	doctype: str,
	source_document: str,
	target: str,
	order_by: str = "creation asc",
	renamed: dict | None = None,
) -> dict[str, str]:
	"""Copy rows raw, so a nested set keeps its lft and rgt. Returns old name to new name.
	`renamed` maps the section links of a reference onto the copied sections."""
	rows = frappe.get_all(
		doctype, filters={"source_document": source_document}, fields=["*"], order_by=order_by
	)
	names = {row.name: frappe.generate_hash(length=10) for row in rows}
	for row in rows:
		values = {key: value for key, value in row.items() if key not in SKIPPED_FIELDS}
		values["source_document"] = target
		if doctype == "Source Section":
			values["parent_source_section"] = names.get(row.parent_source_section)
			values["old_parent"] = names.get(row.old_parent)
			values["wiki_document"] = None
		if renamed:
			values["from_section"] = renamed.get(row.from_section)
			values["to_section"] = renamed.get(row.to_section)
		doc = frappe.new_doc(doctype)
		doc.update({**values, "name": names[row.name]})
		doc.db_insert()
	return names


@frappe.whitelist(methods=["POST"])
def delete_import(import_name: str) -> None:
	"""Delete an import with its document, draft wiki, review decisions and logs."""
	from wikify.tests import _cleanup

	assert_allowed()
	space = frappe.db.get_value("Wikify Import", import_name, "wiki_space")
	document = frappe.db.get_value("Wikify Import", import_name, "source_document")
	if space:
		_cleanup._delete_wiki_space_rows(space)
	if document:
		_cleanup._delete_document_rows(document)
	frappe.db.delete("Import Log Entry", {"import": import_name})
	frappe.db.delete("Import Run", {"import": import_name})
	frappe.db.delete("Wikify Category Link", {"parenttype": "Wikify Import", "parent": import_name})
	frappe.db.delete("Wikify Import", {"name": import_name})


@frappe.whitelist(methods=["POST"])
def report_progress(import_name: str, step: str, label: str) -> None:
	"""Tell the open page about a step, the way the import job does it."""
	from wikify.jobs._util import publish_progress

	assert_allowed()
	publish_progress(import_name, 10, label, step=step)


@frappe.whitelist(methods=["POST"])
def delete_wiki_page(wiki_document: str) -> None:
	"""Delete a page a spec created, clearing the review decisions that link to it."""
	assert_allowed()
	frappe.db.set_value("Wikify Review Decision", {"wiki_document": wiki_document}, "wiki_document", None)
	frappe.db.set_value(
		"Wikify Review Decision",
		{"target_doctype": "Wiki Document", "target_name": wiki_document},
		"target_name",
		None,
	)
	frappe.delete_doc("Wiki Document", wiki_document, ignore_permissions=True, force=True)

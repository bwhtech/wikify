# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import frappe
from frappe.utils.nestedset import get_descendants_of

from wikify.wikify.doctype.wikify_import.wikify_import import update_import_count


def _finalized(delete_fn) -> None:
	frappe.db.rollback()
	delete_fn()
	# nosemgrep
	frappe.db.commit()


def delete_document(sd_name: str) -> None:
	_finalized(lambda: _delete_document_rows(sd_name))


def _delete_document_rows(sd_name: str) -> None:
	imports = frappe.get_all(
		"Wikify Import", filters={"source_document": sd_name}, fields=["name", "project"]
	)
	projects = {row.project for row in imports}
	imports = [row.name for row in imports]
	if imports:
		frappe.db.delete("Import Log Entry", {"import": ("in", imports)})
		frappe.db.delete("Import Run", {"import": ("in", imports)})
		frappe.db.delete(
			"File", {"attached_to_doctype": "Wikify Import", "attached_to_name": ("in", imports)}
		)
		frappe.db.delete("Wikify Category Link", {"parenttype": "Wikify Import", "parent": ("in", imports)})
		frappe.db.delete("Wikify Import", {"name": ("in", imports)})
		for project in projects:
			update_import_count(project)
	pages = frappe.get_all("Source Page", filters={"source_document": sd_name}, pluck="name")
	if pages:
		frappe.db.delete("File", {"attached_to_doctype": "Source Page", "attached_to_name": ("in", pages)})
		frappe.db.delete("Source Page", {"name": ("in", pages)})
	sections = frappe.get_all("Source Section", filters={"source_document": sd_name}, pluck="name")
	if sections:
		frappe.db.delete("Wikify Category Link", {"parenttype": "Source Section", "parent": ("in", sections)})
	frappe.db.delete("Section Reference", {"source_document": sd_name})
	frappe.db.delete("Wikify Review Decision", {"source_document": sd_name})
	frappe.db.delete("Source Section", {"source_document": sd_name})
	frappe.db.delete("Source Document", {"name": sd_name})


def delete_wiki_space(space_name: str) -> None:
	_finalized(lambda: _delete_wiki_space_rows(space_name))


def _delete_wiki_space_rows(space_name: str) -> None:
	root = frappe.db.get_value("Wiki Space", space_name, "root_group")
	if root:
		names = frappe.get_all(
			"Wiki Document",
			filters={
				"name": ["in", [root, *get_descendants_of("Wiki Document", root, ignore_permissions=True)]]
			},
			order_by="lft desc",
			pluck="name",
		)
		for name in names:
			frappe.delete_doc("Wiki Document", name, ignore_permissions=True, force=True)
	if frappe.db.exists("Wiki Space", space_name):
		frappe.delete_doc("Wiki Space", space_name, ignore_permissions=True, force=True)


def delete_import(name: str) -> None:
	_finalized(lambda: _delete_import_rows(name))


def _delete_import_rows(name: str) -> None:
	frappe.db.delete("Import Log Entry", {"import": name})
	frappe.db.delete("Import Run", {"import": name})
	frappe.db.delete("Wikify Category Link", {"parenttype": "Wikify Import", "parent": name})
	frappe.db.delete("Wikify Import", {"name": name})


def delete_file(name: str) -> None:
	_finalized(lambda: frappe.delete_doc("File", name, force=True))


def delete_project(name: str) -> None:
	_finalized(lambda: frappe.db.delete("Wikify Project", {"name": name}))


def delete_filter_value(name: str) -> None:
	_finalized(lambda: _delete_filter_value_rows([name]))


def delete_filter(name: str) -> None:
	_finalized(lambda: _delete_filter_rows(name))


def _delete_filter_rows(name: str) -> None:
	_delete_filter_value_rows(frappe.get_all("Wikify Category", filters={"filter": name}, pluck="name"))
	frappe.db.delete("Wikify Filter", {"name": name})


def _delete_filter_value_rows(names: list[str]) -> None:
	if not names:
		return
	frappe.db.delete("Wikify Category Link", {"category": ("in", names)})
	frappe.db.delete("Wikify Category", {"name": ("in", names)})

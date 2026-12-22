# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import frappe
from frappe import _
from wiki.permissions import can_read_space


def can_read_wiki_space(wiki_space: str) -> bool:
	"""Readable through the Wiki app's own roles, or through a Wikify Import that built the space.
	Role restrictions set on the space apply either way."""
	if frappe.has_permission("Wiki Space", "read", doc=wiki_space):
		return True
	return can_read_space(wiki_space) and bool(
		frappe.has_permission("Wikify Import", "read")
		and frappe.get_list("Wikify Import", filters={"wiki_space": wiki_space}, limit=1)
	)


def can_read_wiki_page(wiki_document: str) -> bool:
	if frappe.has_permission("Wiki Document", "read", doc=wiki_document):
		return True
	wiki_space = frappe.db.get_value("Wiki Document", wiki_document, "wiki_space")
	return bool(wiki_space) and can_read_wiki_space(wiki_space)


def readable_projects() -> list[str]:
	if not frappe.has_permission("Wikify Project", ptype="read"):
		return []
	return frappe.get_list("Wikify Project", pluck="name", limit_page_length=0)


def assert_readable(project: str | None, source_document: str | None = None) -> None:
	if source_document and not project:
		project = frappe.db.get_value("Source Document", source_document, "project")
	if not project:
		return
	if not frappe.has_permission("Wikify Project", doc=project):
		frappe.throw(_("You are not allowed to read {0}.").format(project), frappe.PermissionError)


def documents_in_projects(projects: list[str]) -> list[str]:
	return frappe.get_all("Source Document", filters={"project": ["in", projects]}, pluck="name")


def hidden_documents() -> list[str]:
	unreadable = set(frappe.get_all("Wikify Project", pluck="name")) - set(readable_projects())
	if not unreadable:
		return []
	return frappe.get_all("Source Document", filters={"project": ["in", list(unreadable)]}, pluck="name")


def has_app_permission() -> bool:
	if frappe.session.user == "Administrator":
		return True

	return bool(frappe.has_permission("Wikify Import", ptype="read"))


def assert_app_permission() -> None:
	if not has_app_permission():
		frappe.throw(_("You do not have permission to access Wikify."), frappe.PermissionError)

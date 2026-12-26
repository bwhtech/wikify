# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import frappe
from frappe import _
from frappe.database.query import Engine
from frappe.model.document import Document
from frappe.query_builder.functions import IfNull
from pypika.terms import Criterion
from wiki.permissions import MANAGER_ROLES, can_read_space, can_write_space

# The link that gives each record its project. User Permissions reach only direct links to one.
PROJECT_LINKS = {
	"Wikify Import": ("project", "Wikify Project"),
	"Source Document": ("project", "Wikify Project"),
	"Import Log Entry": ("import", "Wikify Import"),
	"Source Page": ("source_document", "Source Document"),
	"Source Section": ("source_document", "Source Document"),
	"Section Reference": ("source_document", "Source Document"),
	"Wikify Review Decision": ("source_document", "Source Document"),
}


def project_query_conditions(user: str, doctype: str) -> Criterion | None:
	"""The `permission_query_conditions` hook: a record is listed when the one it links to is."""
	fieldname, parent = PROJECT_LINKS[doctype]
	link = frappe.qb.DocType(doctype)[fieldname]
	unlinked = IfNull(link, "") == ""
	if not frappe.has_permission(parent, "read", user=user):
		return unlinked
	engine = Engine()
	engine.get_query(parent, user=user)
	readable = engine.get_permission_conditions(parent, engine.table)
	if not readable:
		return None
	return unlinked | link.isin(frappe.qb.from_(engine.table).select(engine.table.name).where(readable))


def has_project_permission(doc: Document, ptype: str, user: str) -> bool:
	"""The `has_permission` hook: a record is open when the one it links to is readable."""
	fieldname, parent = PROJECT_LINKS[doc.doctype]
	names = {doc.get(fieldname)}
	if ptype == "write":
		# Frappe checks a save after it applies the new values, so check the stored link too.
		names.add(frappe.db.get_value(doc.doctype, {"name": doc.name}, fieldname))
	return all(frappe.has_permission(parent, "read", doc=name, user=user) for name in names if name)


def can_read_wiki_space(wiki_space: str) -> bool:
	"""Readable through the Wiki app's own roles, or through a Wikify Import that built the space.
	Role restrictions set on the space apply either way."""
	if frappe.has_permission("Wiki Space", "read", doc=wiki_space):
		return True
	return can_read_space(wiki_space) and bool(
		frappe.has_permission("Wikify Import", "read")
		and frappe.get_list("Wikify Import", filters={"wiki_space": wiki_space}, limit=1)
	)


def can_edit_wiki_space(wiki_space: str) -> bool:
	"""For callers that already checked write access on the import. A space with role rows also
	needs a Write row. An open space does not, because there the Wiki app asks for Wiki Approver."""
	if frappe.db.exists("Wiki Space Role", {"parent": wiki_space, "parenttype": "Wiki Space"}):
		return can_write_space(wiki_space)
	return can_read_wiki_space(wiki_space)


def wiki_space_readers(wiki_space: str) -> dict:
	"""Who can open the space once it is published, by the rules of `wiki.permissions.can_read_space`.
	Managers can always open it, so their roles are left out."""
	roles = set(
		frappe.get_all(
			"Wiki Space Role", filters={"parent": wiki_space, "parenttype": "Wiki Space"}, pluck="role"
		)
	)
	if "Guest" in roles:
		return {"audience": "public", "roles": []}
	if not roles or "All" in roles:
		return {"audience": "logged_in", "roles": []}
	return {"audience": "roles", "roles": sorted(roles - MANAGER_ROLES)}


def can_read_wiki_page(wiki_document: str) -> bool:
	if frappe.has_permission("Wiki Document", "read", doc=wiki_document):
		return True
	wiki_space = frappe.db.get_value("Wiki Document", wiki_document, "wiki_space")
	return bool(wiki_space) and can_read_wiki_space(wiki_space)


def readable_projects() -> list[str]:
	if not frappe.has_permission("Wikify Project", ptype="read"):
		return []
	return frappe.get_list("Wikify Project", pluck="name", limit_page_length=0)


def can_read(project: str | None, source_document: str | None = None) -> bool:
	"""False when either argument belongs to a project the user cannot read."""
	projects = {project}
	if source_document:
		projects.add(frappe.db.get_value("Source Document", source_document, "project"))
	return all(frappe.has_permission("Wikify Project", doc=name) for name in projects if name)


def assert_readable(project: str | None, source_document: str | None = None) -> None:
	if not can_read(project, source_document):
		frappe.throw(
			_("You are not allowed to read {0}.").format(project or source_document), frappe.PermissionError
		)


def assert_readable_file(file_url: str) -> str:
	"""The name of a File with this URL that the user can read."""
	names = frappe.get_all("File", filters={"file_url": file_url}, pluck="name")
	readable = next((name for name in names if frappe.has_permission("File", ptype="read", doc=name)), None)
	if not readable:
		frappe.throw(_("You are not allowed to import {0}.").format(file_url), frappe.PermissionError)
	return readable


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

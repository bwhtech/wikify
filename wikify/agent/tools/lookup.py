from __future__ import annotations

import frappe
from frappe import _

from wikify.api.permission import assert_readable


def find_document(name: str | None) -> str:
	if not name or not frappe.db.exists("Source Document", name):
		frappe.throw(
			_("No document has the id {0}. Pass the document id that current_view shows.").format(name)
		)
	assert_readable(None, name)
	return name


def find_project(project: str | None) -> frappe._dict | None:
	if not project or not frappe.has_permission("Wikify Project", ptype="read"):
		return None
	matched = frappe.get_list(
		"Wikify Project",
		or_filters={"name": project, "project_name": project},
		fields=["name", "project_name"],
		limit=1,
	)
	return matched[0] if matched else None

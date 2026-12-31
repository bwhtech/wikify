import re

import frappe

from wikify.wikify.doctype.wikify_project.wikify_project import free_project_slug

OLD_NAME = re.compile(r"PRJ-\d{4}-\d+")


def execute() -> None:
	"""Rename the projects named by the old series, such as PRJ-2026-00001, to their slug."""
	for project in frappe.get_all("Wikify Project", fields=["name", "project_name"], order_by="creation asc"):
		if OLD_NAME.fullmatch(project.name):
			frappe.rename_doc(
				"Wikify Project",
				project.name,
				free_project_slug(project.project_name),
				force=True,
				show_alert=False,
				rebuild_search=False,
			)

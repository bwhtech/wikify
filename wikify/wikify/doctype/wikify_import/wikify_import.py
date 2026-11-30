# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

RUNNING_STATUSES = ("Queued", "Parsing", "Remediating", "Generating Wiki")


class WikifyImport(Document):
	def after_insert(self) -> None:
		update_import_count(self.project)

	def on_trash(self) -> None:
		if self.status in RUNNING_STATUSES:
			frappe.throw(
				_("{0} is still {1}. Delete it once the job finishes.").format(
					frappe.bold(self.import_title), self.status.lower()
				),
				title=_("Cannot delete"),
			)
		frappe.db.delete("Import Log Entry", {"import": self.name})
		if self.source_document:
			frappe.delete_doc("Source Document", self.source_document, ignore_permissions=True, force=True)
		update_import_count(self.project, excluding=self.name)


def update_import_count(project: str | None, excluding: str | None = None) -> None:
	if not project:
		return
	filters = {"project": project}
	if excluding:
		filters["name"] = ["!=", excluding]
	frappe.db.set_value("Wikify Project", project, "import_count", frappe.db.count("Wikify Import", filters))

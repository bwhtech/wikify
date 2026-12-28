# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class ImportLogEntry(Document):
	pass


def on_doctype_update() -> None:
	frappe.db.add_unique("Import Log Entry", ["import", "idx_seq"])
	frappe.db.add_index("Import Log Entry", ["import", "creation", "idx_seq"])

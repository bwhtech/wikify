# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class SourcePage(Document):
	pass


def on_doctype_update() -> None:
	frappe.db.add_unique("Source Page", ["source_document", "page_no"])

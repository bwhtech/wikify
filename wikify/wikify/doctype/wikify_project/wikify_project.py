# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


class WikifyProject(Document):
	def on_trash(self) -> None:
		count = frappe.db.count("Wikify Import", {"project": self.name})
		if count:
			frappe.throw(
				_("Move or delete this project's {0} import(s) first.").format(count),
				title=_("Project not empty"),
			)
		frappe.db.set_value("Wikify Agent Session", {"project": self.name}, "project", None)

# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


class WikifyFilter(Document):
	def validate(self) -> None:
		self.label = self.label.strip()
		self.plural_label = (self.plural_label or "").strip() or f"{self.label}s"
		self.empty_label = (self.empty_label or "").strip() or _("Not set")
		self.icon = (self.icon or "").strip() or "lucide-tag"

	def on_trash(self) -> None:
		if frappe.db.exists("Wikify Category", {"filter": self.name}):
			frappe.throw(_("Remove the values of {0} first.").format(frappe.bold(self.label)))

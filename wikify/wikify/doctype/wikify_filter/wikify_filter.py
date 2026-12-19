# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count


class WikifyFilter(Document):
	def validate(self) -> None:
		self.label = self.label.strip()
		self.level = self.level or "Document"
		if self.level == "Page":
			self.set_on_project = 0
		self.plural_label = (self.plural_label or "").strip() or f"{self.label}s"
		self.empty_label = (self.empty_label or "").strip() or _("Not set")
		self.icon = (self.icon or "").strip() or "lucide-tag"
		if not self.allow_multiple and not self.is_new() and self.has_value_changed("allow_multiple"):
			self.check_single_values()

	def check_single_values(self) -> None:
		link = frappe.qb.DocType("Wikify Category Link")
		holders = (
			frappe.qb.from_(link)
			.select(link.parent)
			.where(link.filter == self.name)
			.groupby(link.parenttype, link.parent)
			.having(Count("*") > 1)
			.limit(1)
			.run()
		)
		if holders:
			target = _("pages") if self.level == "Page" else _("documents or projects")
			frappe.throw(
				_("Some {0} have more than one {1}. Leave one value on each first.").format(
					target, frappe.bold(self.label)
				)
			)

	def on_trash(self) -> None:
		if frappe.db.exists("Wikify Category", {"filter": self.name}):
			frappe.throw(_("Remove the values of {0} first.").format(frappe.bold(self.label)))

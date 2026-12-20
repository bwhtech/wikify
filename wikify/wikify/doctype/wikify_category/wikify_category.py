# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from wikify.categories import find_value


class WikifyCategory(Document):
	def validate(self) -> None:
		self.label = " ".join((self.label or "").split())
		if not self.label:
			frappe.throw(_("Value is required."))
		if find_value(self.filter, self.label, exclude=self.name):
			frappe.throw(
				_("{0} already has the value {1}.").format(frappe.bold(self.filter), frappe.bold(self.label)),
				frappe.DuplicateEntryError,
			)

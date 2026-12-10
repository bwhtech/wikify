# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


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


def find_value(filter_name: str, label: str, exclude: str | None = None) -> str | None:
	"""The name of the filter's value whose label matches, ignoring case and spaces."""
	wanted = normalize(label)
	for row in frappe.get_all("Wikify Category", filters={"filter": filter_name}, fields=["name", "label"]):
		if row.name != exclude and normalize(row.label) == wanted:
			return row.name
	return None


def normalize(label: str) -> str:
	return "".join(label.split()).casefold()

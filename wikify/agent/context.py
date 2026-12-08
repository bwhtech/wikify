from __future__ import annotations

from dataclasses import dataclass

import frappe


@dataclass
class Ctx:
	project: str | None = None
	source_document: str | None = None

	def default_document(self, explicit: str | None = None) -> str | None:
		"""A Source Document by name, or the document of a Wikify Import (the id in a /wikify/import URL)."""
		if not explicit:
			return self.source_document
		if frappe.db.exists("Source Document", explicit):
			return explicit
		return frappe.db.get_value("Wikify Import", explicit, "source_document") or self.source_document

	def default_project(self, explicit: str | None = None) -> str | None:
		if not explicit:
			return self.project
		if not frappe.has_permission("Wikify Project", ptype="read"):
			return self.project
		matched = frappe.get_list(
			"Wikify Project",
			or_filters={"name": explicit, "project_name": explicit},
			pluck="name",
			limit=1,
		)
		return matched[0] if matched else self.project

	def default_import(self, explicit: str | None = None) -> str | None:
		source_document = self.default_document(explicit)
		if not source_document:
			return None
		return frappe.db.get_value("Wikify Import", {"source_document": source_document}, "name")

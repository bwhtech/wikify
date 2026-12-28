# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import frappe
from frappe.tests import IntegrationTestCase

from wikify.engine import store
from wikify.jobs import _util
from wikify.patches.v1_10 import remove_duplicate_pages, renumber_log_entries
from wikify.tests import _cleanup
from wikify.tests._projects import make_project


class TestDuplicateRowsPatches(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("Duplicate rows")
		self.document = store.create_document("Handbook", project=self.project)
		self.addCleanup(_cleanup.delete_project, self.project)
		self.addCleanup(_cleanup.delete_document, self.document)

	def drop_unique(self, doctype: str, index: str, patch) -> None:
		self.addCleanup(patch.on_doctype_update)
		frappe.db.sql_ddl(f"alter table `tab{doctype}` drop index `{index}`")

	def add_page(self, page_no: int, text: str, cost: float = 0, **values) -> str:
		name = store.add_page(self.document, page_no, "text", text.encode(), text)
		frappe.db.set_value("Source Page", name, {"llm_cost": cost, **values})
		return name

	def decide(self, page: str) -> str:
		issue = {
			"id": f"low_score:{page}",
			"code": "low_score",
			"title": "Low score",
			"target": {"doctype": "Source Page", "name": page},
			"fingerprint": "x",
		}
		return store.add_review_decision(self.document, issue, "accepted")

	def test_the_most_complete_page_is_kept_with_all_that_points_to_the_others(self):
		self.drop_unique("Source Page", "unique_source_document_page_no", remove_duplicate_pages)
		read = {"canonical_source": "vlm", "canonical_markdown": "Text", "remediation_method": "vlm"}
		kept = self.add_page(1, "read", 0.25, **read)
		parsed = self.add_page(1, "parsed", 0.5, canonical_source="baseline", canonical_markdown="Text")
		half = self.add_page(1, "half")
		other = self.add_page(2, "other")
		decision = self.decide(parsed)
		attached = {"attached_to_doctype": "Source Page", "attached_to_name": ["in", [kept, parsed, half]]}
		files = frappe.get_all("File", attached, pluck="name")
		self.assertEqual(len(files), 3)

		for _run in range(2):
			remove_duplicate_pages.execute()
			pages = store.get_page_states(self.document)
			self.assertEqual([page["name"] for page in pages], [kept, other])
			self.assertEqual(frappe.db.get_value("Source Page", kept, "llm_cost"), 0.75)
			self.assertEqual(
				frappe.db.get_value("Wikify Review Decision", decision, ["target_name", "issue_id"]),
				(kept, f"low_score:{kept}"),
			)
			self.assertEqual(frappe.db.count("File", {**attached, "attached_to_name": kept}), 3)
			deleted = {"deleted_doctype": "Source Page", "deleted_name": ["in", [parsed, half]]}
			self.assertEqual(frappe.db.count("Deleted Document", deleted), 2)
		with self.assertRaises(frappe.UniqueValidationError):
			self.add_page(1, "again")

	def test_log_lines_with_the_same_number_are_numbered_again_in_order(self):
		self.drop_unique("Import Log Entry", "unique_import_idx_seq", renumber_log_entries)
		names = [f"IMP-{frappe.generate_hash()}" for _ in range(2)]
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.delete, "Import Log Entry", {"import": ["in", names]})
		mixed, clean = names
		for name, numbers in ((mixed, (0, 1, 1, 1, 2)), (clean, (0, 3, 5))):
			for line, number in enumerate(numbers):
				self.add_line(name, number, line)

		for _run in range(2):
			renumber_log_entries.execute()
			self.assertEqual(self.lines(mixed), [(0, "0"), (1, "1"), (2, "2"), (3, "3"), (4, "4")])
			self.assertEqual(self.lines(clean), [(0, "0"), (3, "1"), (5, "2")])
		self.assertEqual(_util.next_log_seq(mixed), 5)

	def add_line(self, import_name: str, number: int, line: int) -> None:
		entry = frappe.new_doc("Import Log Entry", idx_seq=number, message=str(line))
		entry.set("import", import_name)
		entry.creation = entry.modified = f"2026-12-01 10:00:0{line}"
		entry.owner = entry.modified_by = "Administrator"
		entry.name = frappe.generate_hash(length=10)
		entry.db_insert()

	def lines(self, import_name: str) -> list[tuple]:
		rows = frappe.get_all(
			"Import Log Entry", {"import": import_name}, ["idx_seq", "message"], order_by="creation"
		)
		return [tuple(row.values()) for row in rows]

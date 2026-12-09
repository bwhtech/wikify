# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
import frappe.model.document
from frappe.tests import IntegrationTestCase

from wikify.engine import store
from wikify.engine.loader.sectionizer import Section
from wikify.tests import _cleanup


def _sec(title, level, path, p_start, p_end, markdown=None):
	return Section(
		title=title,
		level=level,
		hierarchy_path=path,
		page_start=p_start,
		page_end=p_end,
		markdown=markdown if markdown is not None else f"body of {title}",
	)


class TestReplaceSectionsIsAtomic(IntegrationTestCase):
	def setUp(self):
		self.source_document = frappe.get_doc(
			{"doctype": "Source Document", "title": "Atomic Rebuild"}
		).insert(ignore_permissions=True)
		store.replace_sections(
			self.source_document.name,
			[
				_sec("1. Alpha", 1, ["1. Alpha"], 1, 1),
				_sec("2. Beta", 1, ["2. Beta"], 2, 2),
				_sec("3. Gamma", 1, ["3. Gamma"], 3, 3),
			],
		)

	def titles(self) -> list[str]:
		return [
			row.title
			for row in frappe.get_all(
				"Source Section",
				filters={"source_document": self.source_document.name},
				fields=["title"],
				order_by="lft asc",
			)
		]

	def test_an_insert_that_throws_leaves_the_previous_tree_standing(self):
		replacement = [
			_sec("A. New", 1, ["A. New"], 1, 1),
			_sec("B. New", 1, ["B. New"], 2, 2),
			_sec("C. New", 1, ["C. New"], 3, 3),
		]
		real_insert = frappe.model.document.Document.insert

		def insert_but_fail_on_the_third(self, *args, **kwargs):
			if self.doctype == "Source Section" and self.title == "C. New":
				raise frappe.ValidationError("insert blew up mid-rebuild")
			return real_insert(self, *args, **kwargs)

		with (
			patch.object(frappe.model.document.Document, "insert", insert_but_fail_on_the_third),
			self.assertRaises(frappe.ValidationError),
		):
			store.replace_sections(self.source_document.name, replacement)

		self.assertEqual(self.titles(), ["1. Alpha", "2. Beta", "3. Gamma"])

	def test_a_successful_rebuild_still_replaces_the_tree(self):
		store.replace_sections(
			self.source_document.name,
			[_sec("A. New", 1, ["A. New"], 1, 1), _sec("B. New", 1, ["B. New"], 2, 2)],
		)
		self.assertEqual(self.titles(), ["A. New", "B. New"])


class TestReplaceSectionsAfterDeadlock(IntegrationTestCase):
	def setUp(self):
		self.source_document = frappe.get_doc(
			{"doctype": "Source Document", "title": "Deadlocked Rebuild"}
		).insert(ignore_permissions=True)
		store.replace_sections(
			self.source_document.name,
			[_sec("1. Alpha", 1, ["1. Alpha"], 1, 1), _sec("2. Beta", 1, ["2. Beta"], 2, 2)],
		)
		# nosemgrep
		frappe.db.commit()
		self.addCleanup(_cleanup.delete_document, self.source_document.name)

	def test_a_deadlocked_insert_retries_and_replaces_the_tree(self):
		replacement = [
			_sec("A. New", 1, ["A. New"], 1, 1),
			_sec("A.1 Child", 2, ["A. New", "A.1 Child"], 1, 1),
			_sec("B. New", 1, ["B. New"], 2, 2),
		]
		real_insert = frappe.model.document.Document.insert
		deadlocked_titles = []

		def insert_but_deadlock_once(document, *args, **kwargs):
			if document.doctype == "Source Section" and document.title == "B. New" and not deadlocked_titles:
				deadlocked_titles.append(document.title)
				frappe.db.sql("rollback")
				raise frappe.QueryDeadlockError("Deadlock found when trying to get lock")
			return real_insert(document, *args, **kwargs)

		with patch.object(frappe.model.document.Document, "insert", insert_but_deadlock_once):
			store.replace_sections(self.source_document.name, replacement)

		rows = frappe.get_all(
			"Source Section",
			filters={"source_document": self.source_document.name},
			fields=["name", "title", "parent_source_section"],
			order_by="lft asc",
		)
		self.assertEqual(deadlocked_titles, ["B. New"])
		self.assertEqual([row.title for row in rows], ["A. New", "A.1 Child", "B. New"])
		self.assertEqual([row.parent_source_section for row in rows], [None, rows[0].name, None])

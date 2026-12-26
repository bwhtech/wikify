# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from wikify.api import imports as imports_api
from wikify.engine import spend, store
from wikify.jobs import review as review_job
from wikify.tests._projects import make_file, make_project


def forget_spending() -> None:
	"""A developer's site can have spent something today."""
	frappe.db.set_value("Source Document", {"llm_cost_today": [">", 0]}, "llm_cost_today", 0)


class TestSpendingLimit(IntegrationTestCase):
	def setUp(self):
		self.use_key("test-key")
		forget_spending()
		self.document = frappe.new_doc("Source Document", title="Spend Test").insert().name

	def use_key(self, key: str) -> None:
		key_patch = patch("wikify.engine.settings.openrouter_key", return_value=key)
		key_patch.start()
		self.addCleanup(key_patch.stop)

	def test_only_the_cost_of_today_counts_and_the_total_is_kept(self):
		store.add_document_cost(self.document, 3)
		frappe.db.set_value("Source Document", self.document, "llm_cost_date", add_days(getdate(), -1))
		self.assertEqual(spend.spent_today(), 0)

		store.add_document_cost(self.document, 1.5)
		store.add_document_cost(self.document, 0.5)
		self.assertEqual(spend.spent_today(), 2)
		self.assertEqual(frappe.db.get_value("Source Document", self.document, "llm_cost"), 5)

	def test_work_stops_at_the_limit_and_zero_means_the_default(self):
		store.add_document_cost(self.document, 2)
		with self.change_settings("Wikify Settings", daily_spend_limit=2):
			self.assertIn("spending limit of $2", spend.stop_reason())
		with self.change_settings("Wikify Settings", daily_spend_limit=0):
			self.assertIsNone(spend.stop_reason())
			store.add_document_cost(self.document, 48)
			self.assertIn("spending limit of $50", spend.stop_reason())

	def test_a_stop_refuses_every_way_to_start_paid_work(self):
		project = make_project("Spend Test")
		file_url = make_file("stopped.pdf")
		failed = frappe.new_doc(
			"Wikify Import", import_title="Failed", project=project, pdf=file_url, status="Failed"
		).insert()
		starts = {
			"import": lambda: imports_api.start_import(file_url, "Stopped", project),
			"batch": lambda: imports_api.start_imports([{"file_url": file_url}], project),
			"retry": lambda: imports_api.retry(failed.name),
			"vision": lambda: review_job.enqueue_vision(failed.name),
		}
		with (
			self.change_settings("Wikify Settings", stop_paid_ai=1),
			patch.object(frappe, "enqueue") as queue,
		):
			for name, start in starts.items():
				with self.subTest(name), self.assertRaisesRegex(spend.SpendingStoppedError, "is stopped"):
					start()
			queue.assert_not_called()
			self.assertEqual(frappe.db.count("Wikify Import", {"project": project}), 1)

			self.use_key("")
			imports_api.start_import(file_url, "No key, no cost", project)
			queue.assert_called_once()

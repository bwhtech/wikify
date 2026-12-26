# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.api import imports as imports_api
from wikify.engine import llm, spend
from wikify.jobs import review as review_job
from wikify.tests._projects import make_file, make_project


def use_test_spending(test: IntegrationTestCase) -> None:
	"""Count in a key of the test, because a developer's site can have spent something today."""
	key = frappe.cache.make_key(f"{spend.CACHE_KEY}:test")
	frappe.cache.delete(key)
	key_patch = patch.object(spend, "today_key", return_value=key)
	key_patch.start()
	test.addCleanup(frappe.cache.delete, key)
	test.addCleanup(key_patch.stop)


class TestSpendingCount(IntegrationTestCase):
	def test_paid_calls_count_for_their_day_and_a_cache_clear_keeps_them(self):
		today = spend.today_key()
		with patch.object(spend, "today", return_value="2000-01-01"):
			self.addCleanup(frappe.cache.delete, spend.today_key())
			self.assertNotEqual(spend.today_key(), today)
			self.assertEqual(spend.spent_today(), 0)
			llm.record_metrics("vlm", "some/model", 1, {"cost": 1.5})
			frappe.clear_cache()
			llm.record_metrics("judge", "some/model", 1, {"cost": 0.5})
			self.assertEqual(spend.spent_today(), 2)


class TestSpendingLimit(IntegrationTestCase):
	def setUp(self):
		self.use_key("test-key")
		use_test_spending(self)

	def use_key(self, key: str) -> None:
		key_patch = patch("wikify.engine.settings.openrouter_key", return_value=key)
		key_patch.start()
		self.addCleanup(key_patch.stop)

	def test_work_stops_at_the_limit_and_zero_means_the_default(self):
		spend.add(2)
		with self.change_settings("Wikify Settings", daily_spend_limit=2):
			self.assertIn("spending limit of $2", spend.stop_reason())
		with self.change_settings("Wikify Settings", daily_spend_limit=0):
			self.assertIsNone(spend.stop_reason())
			spend.add(48)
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

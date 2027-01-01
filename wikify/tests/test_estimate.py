# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date

from wikify.engine import estimate, store
from wikify.jobs._util import insert_log_entry
from wikify.tests._projects import make_project

# Later than anything a developer's site holds, so the documents of the test are the newest.
STARTED = "2099-01-01 10:00:00"
FULL_RUN = {"event": "parse.start"}


class TestEstimate(IntegrationTestCase):
	def setUp(self):
		key_patch = patch("wikify.engine.settings.openrouter_key", return_value="test-key")
		key_patch.start()
		self.addCleanup(key_patch.stop)
		# The documents of one test must not count in the next one.
		self.addCleanup(frappe.db.rollback)
		self.project = make_project("Estimate Test")

	def finish(
		self, pages: int, cost: float, seconds: int | None, start_details: dict | None = FULL_RUN
	) -> str:
		document = frappe.new_doc("Source Document", title="Estimate", page_count=pages, llm_cost=cost)
		document.insert()
		imp = frappe.new_doc("Wikify Import", import_title="Estimate", pdf="/private/files/x.pdf")
		imp.update({"project": self.project, "status": "In Review", "source_document": document.name})
		imp.insert(ignore_permissions=True)
		if seconds is not None:
			imp.db_set({"started_at": STARTED, "completed_at": add_to_date(STARTED, seconds=seconds)})
		if start_details:
			insert_log_entry(
				imp.name, level="info", stage="parse", message="Start", details=json.dumps(start_details)
			)
		return imp.name

	def use_only(self, count: int) -> None:
		"""Look at the documents of this test alone."""
		limit = patch.object(estimate, "RECENT_DOCUMENTS", count)
		limit.start()
		self.addCleanup(limit.stop)

	def test_the_estimate_is_the_mean_of_all_pages_that_were_read(self):
		self.finish(pages=10, cost=0.1, seconds=20)
		self.finish(pages=30, cost=0.1, seconds=100)
		self.use_only(2)
		result = estimate.for_pages(200)
		self.assertAlmostEqual(result["cost"], 1.0)
		self.assertAlmostEqual(result["seconds"], 600)
		self.assertAlmostEqual(estimate.for_one_page()["cost"], 0.005)

	def test_only_the_newest_documents_count(self):
		self.finish(pages=10, cost=50, seconds=10)
		self.finish(pages=10, cost=0.1, seconds=20)
		self.use_only(1)
		self.assertAlmostEqual(estimate.for_pages(10)["cost"], 0.1)

	def test_a_document_that_did_not_finish_or_was_free_does_not_count(self):
		self.finish(pages=10, cost=0.1, seconds=20)
		self.finish(pages=10, cost=50, seconds=None)
		self.finish(pages=10, cost=0, seconds=30)
		self.use_only(1)
		self.assertAlmostEqual(estimate.for_pages(10)["cost"], 0.1)

	def test_a_continued_run_counts_for_the_cost_but_not_for_the_time(self):
		self.finish(pages=10, cost=0.1, seconds=20)
		self.finish(pages=10, cost=0.3, seconds=21, start_details={**FULL_RUN, "resumed": True})
		self.use_only(2)
		self.assertAlmostEqual(estimate.for_pages(10)["cost"], 0.2)
		self.assertAlmostEqual(estimate.for_pages(10)["seconds"], 20)
		self.use_only(1)
		self.assertEqual(estimate.for_pages(10), {"cost": 0.3, "seconds": None})

	def test_an_import_from_before_the_draft_wiki_does_not_count(self):
		self.finish(pages=10, cost=0.1, seconds=20)
		self.finish(pages=10, cost=0.0001, seconds=20 * 24 * 60 * 60, start_details=None)
		self.use_only(2)
		self.assertAlmostEqual(estimate.for_pages(10)["cost"], 0.1)
		self.assertAlmostEqual(estimate.for_pages(10)["seconds"], 20)
		self.use_only(1)
		self.assertIsNone(estimate.for_pages(10))

	def test_there_is_no_estimate_without_history_or_without_paid_work(self):
		with patch.object(store, "get_finished_documents", return_value=[]):
			self.assertIsNone(estimate.for_pages(10))
		self.finish(pages=10, cost=0.1, seconds=20)
		with patch("wikify.engine.settings.openrouter_key", return_value=""):
			self.assertIsNone(estimate.for_pages(10))

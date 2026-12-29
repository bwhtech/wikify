# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import unittest
from unittest.mock import patch

from frappe.utils import add_to_date, now_datetime

from wikify.jobs import progress
from wikify.jobs.progress import STEPS, ImportProgress

START = now_datetime()


class TestImportProgress(unittest.TestCase):
	def setUp(self):
		self.seconds = 0.0
		self.publish = self.start_patch("publish_progress")
		self.for_one_page = self.start_patch("estimate.for_one_page", return_value={"cost": 1, "seconds": 2})
		self.start_patch("monotonic", side_effect=lambda: self.seconds)
		self.start_patch("now_datetime", side_effect=lambda: add_to_date(START, seconds=self.seconds))

	def start_patch(self, name: str, **kwargs):
		patcher = patch(f"wikify.jobs.progress.{name}", **kwargs)
		self.addCleanup(patcher.stop)
		return patcher.start()

	def seconds_left(self, run: ImportProgress) -> float:
		return (run.expected_end - progress.now_datetime()).total_seconds()

	def work(self, run: ImportProgress, step: str, seconds_per_page: float, pages: int, start: int = 0):
		"""Yields after each page."""
		for done in range(start + 1, pages + 1):
			self.seconds += seconds_per_page
			run.advance(step, done / pages, f"Page {done}/{pages}")
			yield done

	def test_the_steps_fill_the_whole_percentage_in_order(self):
		edges = [edge for step in STEPS.values() for edge in step]
		self.assertEqual((edges[0], edges[-1]), (0, 100))
		self.assertEqual(edges[1:-1:2], edges[2:-1:2])

	def test_the_percentage_never_goes_back_and_carries_the_step(self):
		run = ImportProgress("IMP", 10)
		run.enter("read", "Parsing")
		list(self.work(run, "read", 1, 10))
		run.enter("improve", "Improving 10 pages")
		list(self.work(run, "improve", 1, 10))
		for step in ("sections", "tags", "build", "build"):
			run.enter(step, step)
		calls = self.publish.call_args_list
		percents = [call.args[1] for call in calls]
		self.assertEqual(percents, sorted(percents))
		self.assertLessEqual(percents[-1], 100)
		self.assertEqual(list(dict.fromkeys(call.kwargs["step"] for call in calls)), list(STEPS))

	def test_the_first_guess_comes_from_past_documents(self):
		run = ImportProgress("IMP", 100)
		run.enter("read", "Parsing")
		self.assertAlmostEqual(self.seconds_left(run), 200, delta=1)

	def test_without_past_documents_there_is_no_guess_until_pages_are_improved(self):
		self.for_one_page.return_value = None
		run = ImportProgress("IMP", 100)
		run.enter("read", "Parsing")
		list(self.work(run, "read", 1, 100))
		self.assertIsNone(run.expected_end)
		run.enter("improve", "Improving")
		list(self.work(run, "improve", 4, 100, start=0))
		self.assertIsNotNone(run.expected_end)

	def test_a_slow_run_moves_the_end_later(self):
		run = ImportProgress("IMP", 100)
		run.enter("read", "Parsing")
		list(self.work(run, "read", 1, 100))
		run.enter("improve", "Improving")
		for done in self.work(run, "improve", 8, 100):
			if done == 90:
				break
		self.assertGreater(self.seconds_left(run), 60)

	def test_a_steady_run_keeps_its_end(self):
		run = ImportProgress("IMP", 100)
		run.enter("read", "Parsing")
		ends = {run.expected_end}
		for _ in self.work(run, "read", 0.5, 100):
			ends.add(run.expected_end)
		run.enter("improve", "Improving")
		for _ in self.work(run, "improve", 1.3, 100):
			ends.add(run.expected_end)
		self.assertLessEqual(len(ends), 3)

	def test_work_of_an_earlier_run_does_not_make_this_one_look_fast(self):
		run = ImportProgress("IMP", 100)
		run.enter("improve", "Improving 50 remaining pages", kept=0.5)
		self.assertEqual(run.percent, 57.5)
		self.assertEqual(run.worked, 0)
		self.assertAlmostEqual(self.seconds_left(run), 85, delta=1)

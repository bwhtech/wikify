# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from threading import Event
from time import sleep
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from rq.job import JobStatus

from wikify.api import imports as imports_api
from wikify.engine import generate, remediate, settings
from wikify.errors import KeyRejectedError
from wikify.jobs import _util, cancel, parse, stalled
from wikify.tests import _cleanup
from wikify.tests._projects import make_file, make_project
from wikify.tests.test_import_idempotency import run_together
from wikify.tests.test_remediate_pipeline import _fake_chat

PAGES = 4
PINNED_SETTINGS = {"judge_all_pages": 0, "remediation_workers": 1}


class TestImportRunOwner(IntegrationTestCase):
	"""The run and the retry that replaces it each have their own database connection."""

	def setUp(self):
		read_setting = settings.get
		self.reads = 0
		self.read_numbers = count(1)
		self.on_first_read: Callable[[], None] = lambda: None
		self.on_second_read: Callable[[], None] = lambda: None
		self.enqueue = self.start_patch(frappe, "enqueue")
		self.start_patch(frappe, "publish_realtime")
		self.start_patch(imports_api, "is_job_enqueued", return_value=False)
		self.start_patch(settings, "get", side_effect=lambda f: PINNED_SETTINGS.get(f, read_setting(f)))
		for target, replacement in {
			"llm.has_openrouter": lambda: True,
			"llm.chat_completion": _fake_chat,
			"remediate.clean_markdown": lambda markdown, **_: markdown,
			"remediate.vlm.parse_page_image": self.read_page,
		}.items():
			patcher = patch(f"wikify.engine.{target}", side_effect=replacement)
			patcher.start()
			self.addCleanup(patcher.stop)

		self.project = make_project("Run owner")
		self.pdf = make_file("handbook.pdf", PAGES)
		self.addCleanup(self.delete_records)
		self.name = imports_api.start_import(self.pdf, "Handbook", self.project)
		# nosemgrep
		frappe.db.commit()

	def start_patch(self, target, name: str, **kwargs):
		patcher = patch.object(target, name, **kwargs)
		self.addCleanup(patcher.stop)
		return patcher.start()

	def delete_records(self) -> None:
		frappe.db.rollback()
		for document in frappe.get_all("Source Document", {"import": self.name}, ["name", "wiki_space"]):
			if document.wiki_space:
				_cleanup.delete_wiki_space(document.wiki_space)
			_cleanup.delete_document(document.name)
		_cleanup.delete_import(self.name)
		for file in frappe.get_all("File", {"file_url": self.pdf}, pluck="name"):
			_cleanup.delete_file(file)
		_cleanup.delete_project(self.project)

	def read_page(self, *_args, **_kwargs) -> str:
		self.reads = number = next(self.read_numbers)
		if number == 1:
			self.on_first_read()
		elif number == 2:
			self.on_second_read()
		return "handbook.pdf"

	def queued_job(self) -> dict:
		kwargs = self.enqueue.call_args.kwargs
		return {key: kwargs[key] for key in ("import_name", "run_id") if key in kwargs}

	def stop_run(self) -> None:
		with patch.object(stalled, "get_job_status", return_value=JobStatus.FAILED):
			self.assertTrue(stalled.check_import(self.name))

	def replace_run(self) -> None:
		run_together(self.stop_run)
		run_together(lambda: imports_api.retry(self.name))
		self.lines_when_replaced = self.count_lines()

	def cancel(self) -> None:
		run_together(lambda: imports_api.cancel_import(self.name))
		self.lines_when_cancelled = self.count_lines()

	def assert_cancelled(self) -> None:
		saved = self.saved("status", "stage_label", "stage_key", "error", "wiki_space")
		self.assertEqual(saved, ("Failed", "Cancelled", cancel.CANCELLED, None, None))
		self.assertEqual(self.count_lines(), self.lines_when_cancelled)

	def refuse_changed_rows(self) -> None:
		"""Stock MariaDB 11.8 refuses to lock a row that changed after the transaction's first read."""
		if frappe.db.db_type != "mariadb":
			self.skipTest("Only MariaDB has this setting")
		frappe.db.sql("set session innodb_snapshot_isolation = 1")
		self.addCleanup(frappe.db.sql, "set session innodb_snapshot_isolation = default")

	def count_lines(self) -> int:
		[count] = run_together(lambda: frappe.db.count("Import Log Entry", {"import": self.name}))
		return count

	def saved(self, *fields: str) -> tuple:
		frappe.db.rollback()
		return tuple(frappe.db.get_value("Wikify Import", self.name, fields))

	def improved_pages(self) -> int:
		document = frappe.db.get_value("Wikify Import", self.name, "source_document")
		filters = {"source_document": document, "remediation_method": ("is", "set")}
		return frappe.db.count("Source Page", filters)

	def test_a_replaced_run_saves_nothing_and_stops_paying_when_redis_is_lost(self):
		def replace_and_lose_redis():
			self.replace_run()
			frappe.cache.delete_keys("wikify_import")

		self.on_first_read = replace_and_lose_redis
		parse.run(**self.queued_job())

		self.assertEqual(self.saved("status", "stage_label", "error"), ("Processing", "Queued", None))
		self.assertEqual(self.improved_pages(), 0)
		self.assertEqual(self.count_lines(), self.lines_when_replaced)
		# One worker sends the next page while it waits for the first.
		self.assertLessEqual(self.reads, 2)

	def test_a_stopped_run_without_a_retry_saves_nothing(self):
		self.on_first_read = lambda: run_together(self.stop_run)
		parse.run(**self.queued_job())

		self.assertEqual(self.saved("status", "error"), ("Failed", stalled.STALLED_ERROR))
		self.assertEqual(self.improved_pages(), 0)

	def test_a_retry_does_not_wait_for_the_open_reads_of_a_stopped_run(self):
		is_refused = Event()
		lock_current_run = _util.lock_current_run

		def lock_and_notice(*owner):
			try:
				lock_current_run(*owner)
			except _util.SupersededRunError:
				is_refused.set()
				raise

		def retry_while_open():
			self.assertTrue(is_refused.wait(timeout=20))
			run_together(lambda: imports_api.retry(self.name))

		self.on_first_read = lambda: run_together(self.stop_run)
		self.on_second_read = retry_while_open
		with (
			patch.dict(PINNED_SETTINGS, remediation_workers=2),
			patch.object(_util, "lock_current_run", side_effect=lock_and_notice),
		):
			parse.run(**self.queued_job())
		self.assertEqual(self.saved("status", "stage_label", "error"), ("Processing", "Queued", None))
		self.assertEqual(self.improved_pages(), 0)

	def test_a_replaced_run_ends_quietly_when_the_database_refuses_its_lock(self):
		self.refuse_changed_rows()
		self.on_first_read = self.replace_run
		parse.run(**self.queued_job())

		self.assertEqual(self.saved("status", "stage_label", "error"), ("Processing", "Queued", None))
		self.assertEqual(self.improved_pages(), 0)
		self.assertEqual(self.count_lines(), self.lines_when_replaced)

	def test_an_import_is_deleted_with_its_run(self):
		self.stop_run()
		frappe.delete_doc("Wikify Import", self.name)
		self.assertFalse(frappe.db.exists("Import Run", {"import": self.name}))

	def test_a_run_replaced_while_it_builds_the_wiki_does_not_link_it(self):
		set_document_wiki = generate.store.set_document_wiki

		def replace_at_the_end(*args, **kwargs):
			set_document_wiki(*args, **kwargs)
			if kwargs.get("status") == "Wiki-Generated":
				self.replace_run()

		with patch.object(generate.store, "set_document_wiki", side_effect=replace_at_the_end):
			parse.run(**self.queued_job())
		self.assertEqual(self.saved("status", "stage_label", "wiki_space"), ("Processing", "Queued", None))
		self.assertEqual(self.count_lines(), self.lines_when_replaced)

		parse.run(**self.queued_job())
		status, wiki_space = self.saved("status", "wiki_space")
		self.assertEqual(status, "In Review")
		self.assertTrue(wiki_space)

	def test_a_replaced_job_that_starts_late_changes_nothing(self):
		late_job = self.queued_job()
		self.replace_run()
		parse.run(**self.queued_job())
		before = self.saved("status", "started_at", "completed_at", "modified")
		lines = self.count_lines()

		parse.run(**late_job)
		self.assertEqual(before[0], "In Review")
		self.assertEqual(self.saved("status", "started_at", "completed_at", "modified"), before)
		self.assertEqual(self.count_lines(), lines)

	def rename(self) -> None:
		run_together(lambda: frappe.db.set_value("Wikify Import", self.name, "import_title", "Renamed"))

	def test_a_document_renamed_before_the_ai_stops_says_why_it_stopped(self):
		def reject(*_args, **_kwargs):
			self.read_page()
			raise KeyRejectedError("The key was rejected.")

		self.on_first_read = self.rename
		self.refuse_changed_rows()
		self.start_patch(remediate, "clean_markdown", side_effect=reject)
		self.start_patch(remediate.vlm, "parse_page_image", side_effect=reject)
		parse.run(**self.queued_job())
		self.assertEqual(self.saved("status", "error"), ("Failed", "The key was rejected."))

	def test_a_document_renamed_during_a_read_keeps_the_page(self):
		self.on_first_read = self.rename
		self.refuse_changed_rows()
		parse.run(**self.queued_job())

		self.assertEqual(self.saved("status", "import_title"), ("In Review", "Renamed"))
		self.assertEqual((self.improved_pages(), self.reads), (PAGES, PAGES))

	def test_a_cancelled_run_saves_nothing_more_and_stops_paying(self):
		self.on_first_read = self.cancel
		parse.run(**self.queued_job())

		self.assert_cancelled()
		self.assertEqual(self.improved_pages(), 0)
		# One worker sends the next page while it waits for the first.
		self.assertLessEqual(self.reads, 2)

	def test_a_cancelled_run_ends_quietly_when_the_database_refuses_its_lock(self):
		self.refuse_changed_rows()
		self.on_first_read = self.cancel
		parse.run(**self.queued_job())
		self.assert_cancelled()

	def test_an_import_that_is_cancelled_in_the_queue_never_starts(self):
		self.cancel()
		parse.run(**self.queued_job())

		self.assert_cancelled()
		self.assertEqual(self.reads, 0)
		self.assertEqual(self.saved("started_at", "source_document"), (None, None))

	def test_a_cancelled_import_goes_on_from_its_finished_pages(self):
		def cancel_after_a_page():
			for _attempt in range(200):
				if run_together(self.improved_pages)[0]:
					break
				sleep(0.05)
			self.cancel()

		self.on_second_read = cancel_after_a_page
		parse.run(**self.queued_job())
		self.assert_cancelled()
		kept = self.improved_pages()
		pages = imports_api.get_remaining_work(self.name)["pages"]
		self.assertEqual((pages["total"], pages["finished"]), (PAGES, kept))
		self.assertGreater(kept, 0)

		reads = self.reads
		imports_api.retry(self.name)
		self.assertEqual(self.saved("stage_label", "stage_key", "expected_end"), ("Queued", None, None))
		parse.run(**self.queued_job())
		self.assertEqual(self.saved("status", "stage_key"), ("In Review", None))
		self.assertEqual(self.reads - reads, PAGES - kept)

	def test_a_cancelled_import_can_be_deleted_while_its_job_still_runs(self):
		def cancel_and_delete():
			self.cancel()
			run_together(lambda: frappe.delete_doc("Wikify Import", self.name))

		self.on_first_read = cancel_and_delete
		parse.run(**self.queued_job())
		frappe.db.rollback()
		self.assertFalse(frappe.db.exists("Wikify Import", self.name))
		self.assertFalse(frappe.db.exists("Source Document", {"import": self.name}))
		self.assertFalse(frappe.db.exists("Import Log Entry", {"import": self.name}))

	def test_a_job_that_finishes_first_wins_from_a_cancel(self):
		commit_run = _util.commit_run
		site = frappe.local.site
		cancels = []

		def read_and_cancel():
			if frappe.db.db_type == "mariadb":
				frappe.db.sql("set session innodb_snapshot_isolation = 1")
			frappe.db.get_value("Wikify Import", self.name, "status")
			imports_api.cancel_import(self.name)

		def cancel_on_another_thread():
			frappe.init(site)
			run_together(read_and_cancel)

		def commit_while_cancelled():
			finishing = frappe.db.get_value("Wikify Import", self.name, "status") == "In Review"
			if finishing and not cancels:
				cancels.append(pool.submit(cancel_on_another_thread))
				# The cancel now waits for the row that this commit releases.
				sleep(0.5)
			commit_run()

		with (
			ThreadPoolExecutor(1) as pool,
			patch.object(_util, "commit_run", side_effect=commit_while_cancelled),
		):
			parse.run(**self.queued_job())
			with self.assertRaisesRegex(frappe.ValidationError, "not running any more"):
				cancels[0].result()
		status, wiki_space = self.saved("status", "wiki_space")
		self.assertEqual(status, "In Review")
		self.assertTrue(wiki_space)

	def test_a_cancel_while_the_wiki_is_built_does_not_link_it(self):
		set_document_wiki = generate.store.set_document_wiki

		def cancel_at_the_end(*args, **kwargs):
			set_document_wiki(*args, **kwargs)
			if kwargs.get("status") == "Wiki-Generated":
				self.cancel()

		with patch.object(generate.store, "set_document_wiki", side_effect=cancel_at_the_end):
			parse.run(**self.queued_job())
		self.assert_cancelled()

	def test_a_running_import_says_which_step_runs_and_when_it_may_end(self):
		steps = []

		def note_step():
			[saved] = run_together(lambda: self.saved("stage_key", "stage_progress"))
			steps.append(saved)

		self.on_first_read = note_step
		parse.run(**self.queued_job())
		self.assertEqual(steps, [("improve", 25)])
		self.assertEqual(self.saved("stage_key", "stage_progress", "expected_end"), (None, 100, None))

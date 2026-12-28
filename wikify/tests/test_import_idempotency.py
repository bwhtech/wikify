# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from redis.exceptions import ConnectionError as RedisConnectionError

from wikify.api import imports as imports_api
from wikify.engine import store
from wikify.jobs import _util
from wikify.roles import WIKIFY_MANAGER
from wikify.tests import _cleanup
from wikify.tests._projects import make_file, make_project, make_role_user


def run_together(*calls: Callable) -> list:
	"""Run each call in its own database connection, all at the same time."""
	site = frappe.local.site
	barrier = Barrier(len(calls))

	def run(call: Callable):
		frappe.init(site)
		frappe.connect()
		try:
			barrier.wait(timeout=10)
			result = call()
			# nosemgrep
			frappe.db.commit()
			return result
		finally:
			frappe.destroy()

	with ThreadPoolExecutor(len(calls)) as pool:
		return [future.result() for future in [pool.submit(run, call) for call in calls]]


class TestImportIdempotency(IntegrationTestCase):
	def setUp(self):
		enqueue = patch.object(frappe, "enqueue")
		self.enqueue = enqueue.start()
		self.addCleanup(enqueue.stop)
		self.project = make_project("Idempotency")
		self.files: list[str] = []
		self.addCleanup(self.delete_records)

	def delete_records(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		for name in self.imports():
			_cleanup.delete_import(name)
		for name in frappe.get_all("Source Document", {"project": self.project}, pluck="name"):
			_cleanup.delete_document(name)
		for file_url in self.files:
			for name in frappe.get_all("File", {"file_url": file_url}, pluck="name"):
				_cleanup.delete_file(name)
		_cleanup.delete_project(self.project)

	def imports(self) -> list[str]:
		return frappe.get_all("Wikify Import", {"project": self.project}, pluck="name", order_by="name")

	def upload(self, key: str | None = None) -> dict:
		file_url = make_file("handbook.pdf")
		self.files.append(file_url)
		# nosemgrep
		frappe.db.commit()
		return {"file_url": file_url, "title": "Handbook", "request_key": key}

	def make_document(self) -> str:
		document = store.create_document("Handbook", project=self.project)
		# nosemgrep
		frappe.db.commit()
		return document

	def start(self, *files: dict) -> list[str]:
		return imports_api.start_imports(list(files), self.project)

	def test_two_starts_at_the_same_time_make_one_set_of_imports(self):
		files = [self.upload(frappe.generate_hash()) for _ in range(2)]
		first, second = run_together(*[lambda: self.start(*files)] * 2)
		frappe.db.rollback()
		self.assertEqual(first, second)
		self.assertEqual(self.imports(), sorted(first))

	def test_a_start_that_is_sent_again_makes_only_the_files_that_are_new(self):
		sent, added = self.upload(frappe.generate_hash()), self.upload(frappe.generate_hash())
		[name] = self.start(sent)
		again, new = self.start(sent, added)
		self.assertEqual(again, name)
		self.assertEqual(self.imports(), sorted([name, new]))
		self.assertEqual(self.enqueue.call_count, 2)

	def test_start_import_takes_a_key_too(self):
		file, key = self.upload(), frappe.generate_hash()
		names = {
			imports_api.start_import(file["file_url"], "Handbook", self.project, request_key=key)
			for _ in range(2)
		}
		self.assertEqual(self.imports(), list(names))

	def test_the_same_pdf_can_be_imported_again(self):
		file = self.upload()
		names = [
			*self.start(file),
			*self.start(file),
			*self.start({**file, "request_key": frappe.generate_hash()}),
		]
		self.assertEqual(len(set(names)), 3)
		self.assertEqual(self.imports(), sorted(names))

	def test_a_failed_start_does_not_block_the_next_one(self):
		file = self.upload(frappe.generate_hash())
		with (
			patch.object(imports_api, "announce_imports_changed", side_effect=RuntimeError),
			self.assertRaises(RuntimeError),
		):
			self.start(file)
		frappe.db.rollback()
		self.assertEqual(self.imports(), [])
		self.assertEqual(self.start(file), self.imports())

	def test_a_key_never_gives_the_import_of_another_user(self):
		file = self.upload(frappe.generate_hash())
		self.start(file)
		# nosemgrep
		frappe.db.commit()
		frappe.set_user(make_role_user("wikify-manager", WIKIFY_MANAGER))
		mine = self.upload(file["request_key"])
		with self.assertRaises(frappe.UniqueValidationError):
			self.start(mine)

	def test_a_document_has_each_page_once(self):
		document = self.make_document()
		store.add_page(document, 1, "text", b"png", "First")
		with self.assertRaises(frappe.UniqueValidationError):
			store.add_page(document, 1, "text", b"png", "Second")
		self.assertEqual([page["baseline_markdown"] for page in store.get_pages(document)], ["First"])

	def test_costs_added_at_the_same_time_are_all_counted(self):
		document = self.make_document()
		page = store.add_page(document, 1, "text", b"png", "First")
		# nosemgrep
		frappe.db.commit()

		def spend():
			for _ in range(25):
				store.add_document_cost(document, store.add_page_cost(page, [{"cost": 0.01}]))
				# nosemgrep
				frappe.db.commit()

		run_together(spend, spend)
		frappe.db.rollback()
		self.assertAlmostEqual(frappe.db.get_value("Source Page", page, "llm_cost"), 0.5)
		self.assertAlmostEqual(frappe.db.get_value("Source Document", document, "llm_cost"), 0.5)

	def test_log_lines_get_their_own_numbers_without_redis(self):
		[name] = self.start(self.upload())
		# nosemgrep
		frappe.db.commit()

		def write_lines():
			for _ in range(10):
				_util.log(name, "info", "parse", "Line")

		with patch.object(type(frappe.cache), "eval", side_effect=RedisConnectionError):
			run_together(write_lines, write_lines)
		frappe.db.rollback()
		numbers = frappe.get_all("Import Log Entry", {"import": name}, pluck="idx_seq")
		self.assertEqual(len(numbers), 20)
		self.assertEqual(len(set(numbers)), 20)

	def test_a_taken_log_number_is_skipped_without_a_message(self):
		[name] = self.start(self.upload())
		_util.log(name, "info", "parse", "First")
		[taken] = frappe.get_all("Import Log Entry", {"import": name}, pluck="idx_seq")
		messages = len(frappe.get_message_log())
		with patch.object(_util, "next_log_seq", return_value=taken):
			_util.log(name, "info", "parse", "Second")
		lines = frappe.get_all(
			"Import Log Entry", {"import": name}, ["message", "idx_seq"], order_by="idx_seq"
		)
		self.assertEqual([tuple(line.values()) for line in lines], [("First", taken), ("Second", taken + 1)])
		self.assertEqual(len(frappe.get_message_log()), messages)

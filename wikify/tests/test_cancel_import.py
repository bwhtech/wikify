# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

from unittest.mock import MagicMock, patch

import frappe
from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime
from rq.job import JobStatus

from wikify.api import imports as imports_api
from wikify.engine import remaining, store
from wikify.jobs import _util, cancel
from wikify.roles import WIKIFY_MANAGER, WIKIFY_USER
from wikify.tests._projects import make_file, make_project, make_role_user

ESTIMATE = {"cost": 0.004, "seconds": 2.0}


class TestCancelImport(IntegrationTestCase):
	def setUp(self):
		for target, name in ((frappe, "publish_realtime"), (frappe.db, "commit")):
			self.start_patch(target, name)
		self.get_job = self.start_patch(cancel, "get_job", return_value=None)
		self.start_patch(imports_api, "is_job_enqueued", return_value=False)
		self.project = make_project("Cancel")

	def start_patch(self, target, name: str, **kwargs):
		patcher = patch.object(target, name, **kwargs)
		self.addCleanup(patcher.stop)
		return patcher.start()

	def make_import(self, status: str = "Processing", pages: int = 3, **values) -> str:
		imp = frappe.new_doc("Wikify Import", import_title="Cancel", project=self.project, status=status)
		imp.pdf = make_file("cancel.pdf", pages)
		imp.update(values)
		return imp.insert(ignore_permissions=True).name

	def add_page(self, document: str, page_no: int, **values) -> None:
		name = store.add_page(document, page_no, "text", b"png", "text")
		frappe.db.set_value("Source Page", name, {"canonical_source": "baseline", **values})

	def test_only_a_running_import_can_be_cancelled(self):
		for status in ("In Review", "Published", "Failed"):
			name = self.make_import(status)
			with self.subTest(status), self.assertRaises(frappe.ValidationError):
				imports_api.cancel_import(name)
			self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), status)

	def test_an_import_that_has_a_draft_wiki_goes_back_to_review(self):
		name = self.make_import()
		frappe.db.set_value("Wikify Import", name, "wiki_space", "a-space")
		imports_api.cancel_import(name)
		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "In Review")

	def test_a_queued_job_leaves_the_queue_and_a_running_one_is_not_killed(self):
		queued = MagicMock(**{"get_status.return_value": JobStatus.QUEUED})
		self.get_job.return_value = queued
		imports_api.cancel_import(self.make_import())
		queued.delete.assert_called_once()

		running = MagicMock(**{"get_status.return_value": JobStatus.STARTED})
		self.get_job.return_value = running
		imports_api.cancel_import(self.make_import())
		running.delete.assert_not_called()

	def test_a_cancel_needs_write_access_to_the_project_of_the_import(self):
		name = self.make_import()
		reader = make_role_user("wikify-user", WIKIFY_USER)
		manager = make_role_user("wikify-manager", WIKIFY_MANAGER)
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", manager)
		self.addCleanup(frappe.set_user, "Administrator")
		add_user_permission("Wikify Project", make_project("Granted"), manager, ignore_permissions=True)

		for user in (reader, manager):
			frappe.set_user(user)
			with self.subTest(user), self.assertRaises(frappe.PermissionError):
				imports_api.cancel_import(name)
		with self.assertRaises(frappe.PermissionError):
			imports_api.get_remaining_work(name)
		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Processing")

	def test_a_retry_and_a_delete_wait_for_the_job_that_was_cancelled(self):
		name = self.make_import()
		imports_api.cancel_import(name)
		message = "still finishing the pages"
		with patch.object(cancel, "is_job_enqueued", return_value=True):
			self.assertTrue(imports_api.get_remaining_work(name)["is_stopping"])
			with self.assertRaisesRegex(frappe.ValidationError, message):
				imports_api.retry(name)
			with self.assertRaisesRegex(frappe.ValidationError, message):
				frappe.delete_doc("Wikify Import", name)
		self.assertFalse(imports_api.get_remaining_work(name)["is_stopping"])
		frappe.delete_doc("Wikify Import", name)

	def test_the_remaining_work_leaves_out_the_pages_that_are_not_paid_for_again(self):
		document = store.create_document("Cancel")
		self.add_page(document, 1, remediation_method="vlm")
		self.add_page(document, 2)
		self.add_page(document, 3, remediation_method="vlm", remediation_notes="vlm failed: timeout")
		name = self.make_import("Failed", pages=5, source_document=document)
		with (
			patch.object(remaining.llm, "has_openrouter", return_value=True),
			patch.object(remaining.estimate, "for_one_page", return_value=ESTIMATE),
		):
			pages = imports_api.get_remaining_work(name)["pages"]
		self.assertEqual((pages["total"], pages["finished"]), (5, 1))
		self.assertEqual(pages["estimate"], {"cost": 0.016, "seconds": 8.0})

		with patch.object(remaining.llm, "has_openrouter", return_value=False):
			self.assertEqual(imports_api.get_remaining_work(name)["pages"]["finished"], 3)

	def test_a_document_without_its_pdf_has_no_estimate(self):
		name = self.make_import("Failed")
		frappe.db.set_value("Wikify Import", name, "pdf", "/private/files/gone.pdf")
		self.assertIsNone(imports_api.get_remaining_work(name)["pages"])

	def test_only_an_import_that_waits_has_a_place_in_the_queue(self):
		name = self.make_import()
		for status, position, expected in (
			(JobStatus.QUEUED, 4, 4),
			(JobStatus.QUEUED, 0, 0),
			(JobStatus.STARTED, None, None),
		):
			job = MagicMock(**{"get_status.return_value": status, "get_position.return_value": position})
			with self.subTest(status=status), patch.object(_util, "get_job", return_value=job):
				self.assertEqual(imports_api.get_remaining_work(name)["jobs_ahead"], expected)
				frappe.db.set_value("Wikify Import", name, "started_at", now_datetime())
				self.assertIsNone(imports_api.get_remaining_work(name)["jobs_ahead"])
				frappe.db.set_value("Wikify Import", name, "started_at", None)

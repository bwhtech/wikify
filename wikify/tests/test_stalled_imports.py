# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime
from rq.job import JobStatus

from wikify.api import imports as imports_api
from wikify.jobs import stalled
from wikify.tests._projects import get_or_create_project


class TestStalledImports(IntegrationTestCase):
	def make_import(self, status: str, minutes_since_modified: int):
		source_document = frappe.get_doc({"doctype": "Source Document", "title": "Stalled Test"}).insert(
			ignore_permissions=True
		)
		imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Stalled Test Import",
				"project": get_or_create_project("Test Project"),
				"pdf": "/private/files/x.pdf",
				"source_document": source_document.name,
				"status": status,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Wikify Import",
			imp.name,
			"modified",
			add_to_date(now_datetime(), minutes=-minutes_since_modified),
			update_modified=False,
		)
		return imp.name

	def fail_stalled_imports(self, job_status: JobStatus | None) -> None:
		with (
			patch.object(stalled, "get_job_status", return_value=job_status),
			patch("frappe.db.commit"),
			patch.object(frappe, "publish_realtime"),
		):
			stalled.fail_stalled_imports()

	def test_an_import_with_no_live_job_is_marked_failed(self):
		name = self.make_import("Processing", 30)

		self.fail_stalled_imports(job_status=None)

		status, error = frappe.db.get_value("Wikify Import", name, ["status", "error"])
		self.assertEqual(status, "Failed")
		self.assertEqual(error, stalled.STALLED_ERROR)
		self.assertTrue(frappe.db.exists("Import Log Entry", {"import": name, "level": "error"}))

	def test_a_stalled_import_with_a_draft_wiki_returns_to_review(self):
		name = self.make_import("Processing", 30)
		frappe.db.set_value("Wikify Import", name, "wiki_space", "any-space", update_modified=False)

		self.fail_stalled_imports(job_status=None)

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "In Review")

	def test_an_import_with_a_live_job_is_left_running(self):
		name = self.make_import("Processing", 30)

		self.fail_stalled_imports(job_status=JobStatus.STARTED)

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Processing")
		self.assertFalse(frappe.db.get_value("Wikify Import", name, "error"))

	def test_a_recently_updated_import_is_left_running(self):
		name = self.make_import("Processing", 1)

		self.fail_stalled_imports(job_status=None)

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Processing")
		self.assertFalse(frappe.db.get_value("Wikify Import", name, "error"))

	def test_an_import_in_review_is_left_alone(self):
		name = self.make_import("In Review", 30)

		self.fail_stalled_imports(job_status=None)

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "In Review")

	def check_stalled(self, name: str, job_status: JobStatus | None) -> bool:
		with (
			patch.object(stalled, "get_job_status", return_value=job_status),
			patch("frappe.db.commit"),
			patch.object(frappe, "publish_realtime"),
		):
			return imports_api.check_stalled(name)

	def test_opening_a_stuck_import_marks_it_failed(self):
		name = self.make_import("Processing", 30)

		self.assertTrue(self.check_stalled(name, job_status=None))
		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Failed")

	def test_opening_a_waiting_or_fresh_import_changes_nothing(self):
		waiting = self.make_import("Processing", 30)
		fresh = self.make_import("Processing", 1)

		self.assertFalse(self.check_stalled(waiting, job_status=JobStatus.STARTED))
		self.assertFalse(self.check_stalled(fresh, job_status=None))
		self.assertEqual(frappe.db.get_value("Wikify Import", waiting, "status"), "Processing")
		self.assertEqual(frappe.db.get_value("Wikify Import", fresh, "status"), "Processing")

	def test_a_fresh_import_whose_job_failed_is_marked_failed_at_once(self):
		name = self.make_import("Processing", 1)

		self.assertTrue(self.check_stalled(name, job_status=JobStatus.FAILED))
		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Failed")

	def test_a_queued_job_keeps_an_old_import_running(self):
		name = self.make_import("Processing", 30)

		self.fail_stalled_imports(job_status=JobStatus.QUEUED)

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Processing")

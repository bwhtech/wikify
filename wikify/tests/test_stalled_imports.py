# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
import os
import socket
from unittest.mock import MagicMock, patch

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

	def test_a_started_job_whose_local_worker_exited_is_cleared_and_marked_failed(self):
		name = self.make_import("Processing", 1)
		fake_job = MagicMock(id=f"wikify||{name}", worker_name="dead-worker")
		fake_job.get_status.return_value = JobStatus.STARTED
		fake_conn = MagicMock()
		fake_conn.hgetall.return_value = {
			b"hostname": socket.gethostname().encode(),
			b"pid": b"99999999",
			b"current_job": fake_job.id.encode(),
		}

		with (
			patch.object(stalled, "get_job_status", return_value=JobStatus.STARTED),
			patch.object(stalled, "get_job", return_value=fake_job),
			patch.object(stalled, "get_redis_conn", return_value=fake_conn),
			patch.object(stalled.os, "kill", side_effect=ProcessLookupError),
			patch("frappe.db.commit"),
			patch.object(frappe, "publish_realtime"),
		):
			self.assertTrue(imports_api.check_stalled(name))

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Failed")
		fake_conn.srem.assert_called_once_with("rq:workers", "rq:worker:dead-worker")
		fake_conn.delete.assert_called_once_with("rq:worker:dead-worker")
		fake_job.delete.assert_called_once_with(remove_from_queue=True)

	def test_a_started_job_with_a_live_local_worker_stays_processing(self):
		name = self.make_import("Processing", 1)
		fake_job = MagicMock(id=f"wikify||{name}", worker_name="live-worker")
		fake_job.get_status.return_value = JobStatus.STARTED
		fake_conn = MagicMock()
		fake_conn.hgetall.return_value = {
			b"hostname": socket.gethostname().encode(),
			b"pid": str(os.getpid()).encode(),
			b"current_job": fake_job.id.encode(),
		}

		with (
			patch.object(stalled, "get_job_status", return_value=JobStatus.STARTED),
			patch.object(stalled, "get_job", return_value=fake_job),
			patch.object(stalled, "get_redis_conn", return_value=fake_conn),
			patch("frappe.db.commit"),
			patch.object(frappe, "publish_realtime"),
		):
			self.assertFalse(imports_api.check_stalled(name))

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Processing")
		fake_job.delete.assert_not_called()

	def test_an_orphaned_job_on_a_live_worker_clears_only_the_job(self):
		name = self.make_import("Processing", 1)
		fake_job = MagicMock(id=f"wikify||{name}", worker_name="live-worker")
		fake_job.get_status.return_value = JobStatus.STARTED
		fake_conn = MagicMock()
		fake_conn.hgetall.return_value = {
			b"hostname": socket.gethostname().encode(),
			b"pid": str(os.getpid()).encode(),
			b"current_job": b"some-other-job",
		}

		with (
			patch.object(stalled, "get_job_status", return_value=JobStatus.STARTED),
			patch.object(stalled, "get_job", return_value=fake_job),
			patch.object(stalled, "get_redis_conn", return_value=fake_conn),
			patch("frappe.db.commit"),
			patch.object(frappe, "publish_realtime"),
		):
			self.assertTrue(imports_api.check_stalled(name))

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Failed")
		fake_conn.srem.assert_not_called()
		fake_conn.delete.assert_not_called()
		fake_job.get_status.assert_any_call(refresh=True)
		fake_job.delete.assert_called_once_with(remove_from_queue=True)

	def test_a_job_that_finishes_mid_check_is_not_marked_failed(self):
		name = self.make_import("Processing", 1)
		fake_job = MagicMock(id=f"wikify||{name}", worker_name="live-worker")
		fake_job.get_status.side_effect = lambda refresh=False: (
			JobStatus.FINISHED if refresh else JobStatus.STARTED
		)
		fake_conn = MagicMock()
		fake_conn.hgetall.return_value = {
			b"hostname": socket.gethostname().encode(),
			b"pid": str(os.getpid()).encode(),
			b"current_job": b"",
		}

		with (
			patch.object(stalled, "get_job_status", return_value=JobStatus.STARTED),
			patch.object(stalled, "get_job", return_value=fake_job),
			patch.object(stalled, "get_redis_conn", return_value=fake_conn),
			patch("frappe.db.commit"),
			patch.object(frappe, "publish_realtime"),
		):
			self.assertFalse(imports_api.check_stalled(name))

		self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), "Processing")
		fake_conn.delete.assert_not_called()
		fake_job.delete.assert_not_called()

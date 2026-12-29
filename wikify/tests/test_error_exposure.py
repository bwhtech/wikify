# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""Who sees the progress and the errors of an import."""

from __future__ import annotations

import json
import subprocess
from unittest.mock import Mock, patch

import frappe
import pymupdf
import requests
from frappe import client
from frappe.flow import ToolContext
from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype
from frappe.realtime import get_doc_room, has_permission
from frappe.tests import IntegrationTestCase
from frappe.utils import get_bench_path

from wikify.agent import flow, registry
from wikify.engine.verify import harness
from wikify.errors import ReadableError, reader_message
from wikify.jobs import generate, parse
from wikify.jobs._util import log, next_log_seq, publish_progress
from wikify.patches.v1_9 import hide_internal_errors
from wikify.roles import WIKIFY_ADMIN, WIKIFY_MANAGER, WIKIFY_USER
from wikify.tests._projects import make_project, make_role_user

SERVER_PATH = "/srv/bench/sites/private/files/report.pdf"
RAW_ERROR = f"no such file: '{SERVER_PATH}'"


class TestErrorExposure(IntegrationTestCase):
	def setUp(self):
		for name in ("commit", "rollback"):
			patcher = patch(f"frappe.db.{name}")
			patcher.start()
			self.addCleanup(patcher.stop)
		publish = patch.object(frappe, "publish_realtime")
		self.publish = publish.start()
		self.addCleanup(publish.stop)
		self.addCleanup(frappe.flags.pop, "wikify_run", None)
		self.addCleanup(frappe.set_user, "Administrator")
		self.reader = make_role_user("wikify-user", WIKIFY_USER)
		self.project = make_project("Exposure")
		self.imp = self.make_import()

	def make_import(self) -> str:
		values = {"import_title": "Secret plan", "project": self.project, "pdf": "/private/files/x.pdf"}
		doc = frappe.get_doc({"doctype": "Wikify Import", **values})
		return doc.insert(ignore_permissions=True).name

	def make_log_entry(self, error: str) -> str:
		values = {"level": "error", "message": f"Could not fix a spot: {error}"}
		details = json.dumps({"event": "review.error", "error": error})
		doc = frappe.new_doc("Import Log Entry", idx_seq=next_log_seq(self.imp), details=details, **values)
		doc.set("import", self.imp)
		return doc.insert(ignore_permissions=True).name

	def test_events_reach_only_users_who_can_read_the_import(self):
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", self.reader)
		self.addCleanup(frappe.set_user, "Administrator")
		add_user_permission("Wikify Project", make_project("Granted"), self.reader, ignore_permissions=True)
		self.publish.reset_mock()

		publish_progress(self.imp, 100, "Ready for review", status="In Review")
		log(self.imp, "error", "parse", "Parsed the secret plan", meta={"cost": 1.5})

		sent = [
			(*call.args, call.kwargs["room"])
			for call in self.publish.call_args_list
			if call.args[0].startswith("wikify_")
		]
		progress = {"import": self.imp, "percent": 100, "stage_label": "Ready for review"}
		progress.update(stage_key=None, expected_end=None)
		self.assertEqual(
			sent,
			[
				(
					"wikify_import_progress",
					{**progress, "status": "In Review"},
					get_doc_room("Wikify Import", self.imp),
				),
				("wikify_project_imports_changed", get_doc_room("Wikify Project", self.project)),
				("wikify_import_log", {"import": self.imp}, get_doc_room("Wikify Import", self.imp)),
			],
		)
		frappe.set_user(self.reader)
		for doctype, name in (("Wikify Import", self.imp), ("Wikify Project", self.project)):
			with self.assertRaises(frappe.PermissionError):  # Frappe asks this before a user joins the room
				has_permission(doctype, name)

	def test_a_failed_job_shows_readers_a_plain_message_and_admins_the_traceback(self):
		for job, broken in (
			(parse, "wikify.jobs.parse._ImportRunner.execute"),
			(generate, "wikify.jobs.generate.build_draft"),
		):
			frappe.set_user("Administrator")
			name = self.make_import()
			with (
				self.subTest(job=job.__name__),
				patch(broken, side_effect=pymupdf.FileNotFoundError(RAW_ERROR)),
				self.assertRaises(pymupdf.FileNotFoundError),
			):
				job.run(name)
			statuses = [
				call.args[1].get("status")
				for call in self.publish.call_args_list
				if call.args[0] == "wikify_import_progress" and call.args[1]["import"] == name
			]
			self.assertEqual(statuses[-1], "Failed")
			frappe.set_user(self.reader)
			seen = client.get("Wikify Import", name)
			self.assertIn("The PDF is missing on the server", seen["error"])
			lines = client.get_list("Import Log Entry", ["message", "details"], {"import": name})
			self.assertTrue(lines)
			self.assertNotIn(SERVER_PATH, frappe.as_json([seen, lines]))
			for role, prefix in ((WIKIFY_ADMIN, "wikify-admin"), (WIKIFY_MANAGER, "wikify-manager")):
				frappe.set_user("Administrator")
				frappe.set_user(make_role_user(prefix, role))
				self.assertIn(RAW_ERROR, client.get("Wikify Import", name)["traceback"])

	def test_only_known_errors_keep_their_text(self):
		for error, message in (
			(pymupdf.FileDataError(f"Failed to open file '{SERVER_PATH}'"), "The PDF could not be opened"),
			(requests.HTTPError("some/model failed with 402: Add credits"), "failed with 402: Add credits"),
			(requests.exceptions.InvalidHeader("'Bearer sk-secret'"), "could not be reached (InvalidHeader)"),
			(ReadableError("No key is set."), "No key is set."),
			(frappe.ValidationError("<b>Handbook</b> is locked"), "Handbook is locked"),
			(frappe.ValidationError(f"Cannot access {get_bench_path()}/x"), "error (ValidationError)"),
			(subprocess.TimeoutExpired([SERVER_PATH], 5), "Unexpected error (TimeoutExpired)"),
		):
			with self.subTest(error=type(error).__name__):
				shown = reader_message(error)
				self.assertIn(message, shown)
				for secret in (SERVER_PATH, "sk-secret", get_bench_path()):
					self.assertNotIn(secret, shown)

	def test_a_page_note_hides_an_unexpected_error_and_logs_it(self):
		notes: list[str] = []
		with (
			patch.object(harness, "judge_page", side_effect=FileNotFoundError(RAW_ERROR)),
			patch.object(frappe, "log_error") as log_error,
		):
			harness._run_judge("", "", notes)
		self.assertIn("judge failed: Unexpected error (FileNotFoundError)", notes[0])
		self.assertNotIn(SERVER_PATH, notes[0])
		log_error.assert_called_once()

	def test_the_chat_shows_no_unexpected_error(self):
		schema = {"type": "object", "properties": {}}
		context = ToolContext(session_id="chat", agent=flow.AGENT_NAME, user="Administrator")
		for error, message in (
			(pymupdf.FileNotFoundError(RAW_ERROR), "The PDF is missing on the server"),
			(OSError(RAW_ERROR), "Unexpected error (OSError)"),
			(frappe.ValidationError("<td> is not on the page"), "<td> is not on the page"),
			(frappe.ValidationError(f"Cannot access {get_bench_path()}/x"), "error (ValidationError)"),
		):
			tool = flow.as_flow_tool(registry.Tool("read", "", schema, Mock(side_effect=error)))
			with self.subTest(error=type(error).__name__), patch.object(frappe, "log_error"):
				with self.assertRaises((ReadableError, frappe.ValidationError)) as raised:
					tool(ctx=context)
				self.assertIn(message, str(raised.exception))
				for path in (SERVER_PATH, get_bench_path()):
					self.assertNotIn(path, str(raised.exception))

	def test_a_background_change_shows_no_unexpected_error_of_its_card(self):
		card = Mock(side_effect=OSError(RAW_ERROR))
		change = registry.Tool("change", "", {}, Mock(), mutates=True, card=card, background=True)
		with patch.object(frappe, "log_error"), self.assertRaises(ReadableError) as raised:
			flow.as_flow_tool(change).background({})
		self.assertNotIn(SERVER_PATH, str(raised.exception))

	def test_the_upgrade_hides_errors_that_are_already_stored(self):
		old_traceback = f"Traceback (most recent call last):\n  File {SERVER_PATH}\n"
		stalled = self.make_import()
		frappe.db.set_value("Wikify Import", self.imp, "error", old_traceback)
		frappe.db.set_value("Wikify Import", stalled, "error", "The background job stopped.")
		internal, plain = self.make_log_entry(RAW_ERROR), self.make_log_entry("402 Payment Required")
		page = frappe.get_doc(
			{
				"doctype": "Source Page",
				"page_no": 1,
				"notes": "judge: /api/v1/users is wrong; judge failed: 402 Payment Required",
				"remediation_notes": f"low recall; vlm failed: {RAW_ERROR} failed: x; every candidate scored below",
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)

		hide_internal_errors.execute()

		hidden = hide_internal_errors.HIDDEN
		get_value = frappe.db.get_value
		self.assertEqual(
			get_value("Wikify Import", self.imp, ["error", "traceback"]), (hidden, old_traceback)
		)
		self.assertEqual(
			get_value("Wikify Import", stalled, ["error", "traceback"]), ("The background job stopped.", None)
		)
		message, details = get_value("Import Log Entry", internal, ["message", "details"])
		self.assertEqual(message, f"Could not fix a spot: {hidden}")
		self.assertEqual(json.loads(details), {"event": "review.error", "error": hidden})
		self.assertIn("402 Payment Required", get_value("Import Log Entry", plain, "message"))
		self.assertEqual(
			get_value("Source Page", page.name, ["notes", "remediation_notes"]),
			(
				"judge: /api/v1/users is wrong; judge failed: 402 Payment Required",
				f"low recall; vlm failed: {hidden}; every candidate scored below",
			),
		)

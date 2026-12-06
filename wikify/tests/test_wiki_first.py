# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from unittest.mock import patch

import fitz
import frappe
from frappe.tests.utils import FrappeTestCase

from wikify.engine import classify
from wikify.jobs import parse as parse_job
from wikify.jobs._util import import_job_id
from wikify.patches.v1_2 import wiki_first_statuses
from wikify.tests import _cleanup
from wikify.tests.test_ask_history import make_project
from wikify.wikify.doctype.wikify_import.wikify_import import WikifyImport


class TestStatusMigration(FrappeTestCase):
	def make_import(self, old_status: str, wiki_space: str | None = None, source_document: str | None = None):
		with patch.object(WikifyImport, "make_thumbnail"):
			name = (
				frappe.get_doc(
					{
						"doctype": "Wikify Import",
						"import_title": f"Migrate {old_status}",
						"project": self.project,
						"pdf": "/files/migrate.pdf",
						"status": "Processing",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		frappe.db.set_value(
			"Wikify Import",
			name,
			{"status": old_status, "wiki_space": wiki_space, "source_document": source_document},
		)
		return name

	def setUp(self):
		self.project = make_project("Migrate")
		self.document = frappe.get_doc({"doctype": "Source Document", "title": "Migrate"}).insert(
			ignore_permissions=True
		)

	def test_every_old_status_maps_and_a_second_run_changes_nothing(self):
		running = self.make_import("Parsing")
		needs_draft = self.make_import("Tree Review", source_document=self.document.name)
		cases = {
			running: "Processing",
			self.make_import("Draft"): "Failed",
			self.make_import("Remediating"): "Failed",
			self.make_import("Review", wiki_space="space-a"): "In Review",
			self.make_import("Graphed", wiki_space="space-b"): "In Review",
			needs_draft: "Processing",
			self.make_import("Stopped", wiki_space="space-c"): "In Review",
			self.make_import("Stopped"): "Failed",
			self.make_import("Completed", wiki_space="space-d"): "Published",
			self.make_import("Failed"): "Failed",
		}

		def run():
			with (
				patch.object(
					wiki_first_statuses,
					"is_job_enqueued",
					side_effect=lambda job: job == import_job_id(running),
				),
				patch("frappe.enqueue") as enqueue,
			):
				wiki_first_statuses.execute()
			return enqueue

		def drafts_built(enqueue):
			return [
				call.kwargs["import_name"]
				for call in enqueue.call_args_list
				if call.kwargs["import_name"] in cases
			]

		first = run()
		self.assertEqual(
			{name: frappe.db.get_value("Wikify Import", name, "status") for name in cases}, cases
		)
		self.assertEqual(drafts_built(first), [needs_draft])
		self.assertEqual(first.call_args.args[0], "wikify.jobs.generate.run")

		second = run()
		self.assertEqual(
			{name: frappe.db.get_value("Wikify Import", name, "status") for name in cases}, cases
		)
		self.assertEqual(drafts_built(second), [])


class TestParseJob(FrappeTestCase):
	def setUp(self):
		document = fitz.open()
		page = document.new_page()
		page.insert_text((72, 80), "Ward Manual", fontsize=20)
		page.insert_text((72, 120), "1. Purpose\n\nThis manual explains the ward routine.", fontsize=12)
		pdf = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{frappe.generate_hash(length=6)}-ward.pdf",
				"content": document.tobytes(),
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		project = make_project("Parse job")
		self.imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Ward Manual",
				"project": project,
				"pdf": pdf.file_url,
				"status": "Processing",
			}
		).insert(ignore_permissions=True)
		# The job's log lines commit, so these rows are deleted, not rolled back.
		self.addCleanup(_cleanup.delete_project, project)
		self.addCleanup(lambda: frappe.delete_doc("File", pdf.name, force=True) or frappe.db.commit())

	def test_a_parse_ends_in_review_with_an_unpublished_draft_wiki(self):
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			patch.object(
				classify, "classify_sections", side_effect=lambda sections, *a, **k: ["other"] * len(sections)
			),
			patch("frappe.publish_realtime"),
		):
			parse_job.run(self.imp.name)

		self.imp.reload()
		self.addCleanup(_cleanup.delete_document, self.imp.source_document)
		self.addCleanup(_cleanup.delete_wiki_space, self.imp.wiki_space)
		self.assertEqual(self.imp.status, "In Review")
		self.assertEqual(frappe.db.get_value("Wiki Space", self.imp.wiki_space, "is_published"), 0)
		root = frappe.db.get_value("Wiki Space", self.imp.wiki_space, "root_group")
		pages = frappe.get_all(
			"Wiki Document", filters={"parent_wiki_document": root}, fields=["title", "is_published"]
		)
		self.assertTrue(pages)
		self.assertEqual({page.is_published for page in pages}, {0})

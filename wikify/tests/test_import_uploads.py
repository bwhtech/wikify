# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase

from wikify import source_pdf
from wikify.api import imports as imports_api
from wikify.engine import estimate
from wikify.roles import WIKIFY_MANAGER, WIKIFY_USER
from wikify.tests._projects import make_pdf, make_project, make_role_user


class UploadTestCase(IntegrationTestCase):
	def setUp(self):
		enqueue = patch.object(frappe, "enqueue")
		enqueue.start()
		self.addCleanup(enqueue.stop)
		self.addCleanup(frappe.set_user, "Administrator")
		self.project = make_project("Upload Test")
		# make_pdf gives other bytes on every call.
		self.handbook = make_pdf(f"Handbook {self.id()}")
		self.manager = make_role_user("wikify-manager", WIKIFY_MANAGER)
		frappe.set_user(self.manager)

	def upload(self, content: bytes = b"", name: str = "handbook.pdf") -> Document:
		return source_pdf.save_upload(name, content or self.handbook)

	def start(self, file: Document, title: str = "Handbook") -> str:
		return imports_api.start_import(file.file_url, title, self.project)


class TestDiscardUploads(UploadTestCase):
	def test_an_upload_that_no_import_uses_is_deleted(self):
		kept, dropped = self.upload(make_pdf("Kept")), self.upload(make_pdf("Dropped"))
		imports_api.discard_files(json.dumps([dropped.name]))
		self.assertFalse(frappe.db.exists("File", dropped.name))
		self.assertTrue(frappe.db.exists("File", kept.name))

	def test_the_file_of_an_import_is_kept(self):
		file = self.upload()
		name = self.start(file)
		imports_api.discard_files([file.name])
		self.assertEqual(source_pdf.find_import_file(name).name, file.name)

	def test_a_second_upload_of_an_imported_pdf_goes_and_the_import_keeps_its_file(self):
		name = self.start(self.upload())
		again = self.upload()
		imports_api.discard_files([again.name])
		self.assertFalse(frappe.db.exists("File", again.name))
		self.assertTrue(source_pdf.is_pdf(source_pdf.find_import_file(name)))

	def test_a_file_of_someone_else_or_of_another_kind_is_kept(self):
		text = frappe.new_doc("File", file_name="notes.txt", content="Notes", is_private=1).insert()
		frappe.set_user("Administrator")
		theirs = self.upload()
		frappe.set_user(self.manager)
		imports_api.discard_files([text.name, theirs.name, "no-such-file"])
		self.assertTrue(frappe.db.exists("File", text.name))
		self.assertTrue(frappe.db.exists("File", theirs.name))

	def test_only_a_list_of_names_from_a_user_who_may_import_is_taken(self):
		for files in ({"name": ["like", "%"]}, [["like", "%"]], ["x"] * (imports_api.MAX_BATCH + 1)):
			with self.subTest(files=files), self.assertRaises(frappe.ValidationError):
				imports_api.discard_files(json.dumps(files))
		frappe.set_user(make_role_user("wikify-user", WIKIFY_USER))
		for call in (imports_api.discard_files, imports_api.preview_uploads):
			with self.assertRaises(frappe.PermissionError):
				call([])


class TestPreviewUploads(UploadTestCase):
	def test_the_preview_has_the_pages_and_an_estimate_for_all_of_them(self):
		short, long = self.upload(make_pdf("Short", 2)), self.upload(make_pdf("Long", 5))
		with patch.object(estimate, "for_one_page", return_value={"cost": 0.5, "seconds": 2}):
			preview = imports_api.preview_uploads(json.dumps([short.name, long.name]))
		self.assertEqual(
			preview["files"],
			{short.name: {"pages": 2, "copy": None}, long.name: {"pages": 5, "copy": None}},
		)
		self.assertEqual(preview["pages"], 7)
		self.assertEqual(preview["estimate"], {"cost": 3.5, "seconds": 14})
		with patch.object(estimate, "for_one_page", return_value=None):
			self.assertIsNone(imports_api.preview_uploads([short.name])["estimate"])

	def test_the_same_pdf_in_the_project_is_found_under_any_file_name(self):
		name = self.start(self.upload(), title="Hostel Rules")
		again = self.upload(name="renamed.pdf")
		other_project = make_project("Other Project")
		for project, copy in (
			(self.project, {"name": name, "title": "Hostel Rules"}),
			(other_project, None),
			(None, None),
		):
			with self.subTest(project=project):
				preview = imports_api.preview_uploads([again.name], project)
				self.assertEqual(preview["files"][again.name]["copy"], copy)

	def test_a_copy_in_a_project_that_the_user_cannot_read_stays_hidden(self):
		frappe.set_user("Administrator")
		self.start(self.upload(), title="Secret")
		own_project = make_project("Own Project")
		reader = make_role_user("wikify-one-project", WIKIFY_MANAGER)
		frappe.permissions.add_user_permission("Wikify Project", own_project, reader)
		frappe.set_user(reader)
		again = self.upload()
		self.assertIsNone(
			imports_api.preview_uploads([again.name], self.project)["files"][again.name]["copy"]
		)

	def test_a_file_of_someone_else_is_left_out(self):
		frappe.set_user("Administrator")
		theirs = self.upload()
		frappe.set_user(self.manager)
		self.assertEqual(imports_api.preview_uploads([theirs.name])["files"], {})


class TestUploadNames(UploadTestCase):
	def test_a_blank_title_becomes_the_file_name(self):
		file = self.upload()
		name = self.start(file, title="   ")
		title = frappe.db.get_value("Wikify Import", name, "import_title")
		self.assertEqual(title, file.file_url.rsplit("/", 1)[-1].removesuffix(".pdf"))

	def test_a_very_long_file_name_is_cut_and_still_ends_in_pdf(self):
		file = self.upload(name=f"{'policy ' * 30}.pdf")
		self.assertLessEqual(len(file.file_name), 140)
		self.assertTrue(file.file_name.endswith(".pdf"))
		self.assertTrue(self.start(file))

# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
import json
from unittest.mock import patch

import frappe
import pymupdf
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.model.document import Document
from frappe.realtime import get_doc_room
from frappe.tests import IntegrationTestCase

from wikify import source_pdf
from wikify.api import imports as imports_api
from wikify.categories import PROJECT, get_values, set_values
from wikify.jobs._util import import_job_id
from wikify.patches.v1_9 import attach_import_pdfs
from wikify.roles import WIKIFY_MANAGER, WIKIFY_USER
from wikify.tests._projects import make_file, make_pdf, make_role_user


def _files(n: int) -> list[dict]:
	return [{"file_url": make_file(f"doc{i}.pdf"), "title": f"Doc {i}"} for i in range(n)]


def upload_text(file_name: str) -> Document:
	return frappe.new_doc("File", file_name=file_name, content="Not a PDF", is_private=1).insert()


class TestImportsApi(IntegrationTestCase):
	def setUp(self):
		# retry() and publish() write a log line, which commits; without this each run left its
		# imports behind, stuck in Processing.
		commit = patch("frappe.db.commit")
		commit.start()
		self.addCleanup(commit.stop)
		self.project = frappe.get_doc(
			{
				"doctype": "Wikify Project",
				"project_name": f"Batch Upload Test {frappe.generate_hash(length=6)}",
			}
		).insert(ignore_permissions=True)

	def test_batch_creates_one_import_per_file_in_order(self):
		files = _files(3)
		with patch.object(frappe, "enqueue") as enqueue:
			names = imports_api.start_imports(files, project=self.project.name)

		self.assertEqual(len(names), 3)
		for i, name in enumerate(names):
			imp = frappe.get_doc("Wikify Import", name)
			self.assertEqual(imp.import_title, f"Doc {i}")
			self.assertEqual(imp.pdf, files[i]["file_url"])
			self.assertEqual(imp.project, self.project.name)
			self.assertEqual(imp.status, "Processing")

		self.assertEqual(enqueue.call_count, 3)
		for i, call in enumerate(enqueue.call_args_list):
			self.assertEqual(call.args[0], "wikify.jobs.parse.run")
			self.assertEqual(call.kwargs["queue"], "long")
			self.assertEqual(call.kwargs["import_name"], names[i])
			self.assertEqual(call.kwargs["job_id"], import_job_id(names[i]))
			self.assertTrue(call.kwargs["enqueue_after_commit"])

	def test_the_document_list_hears_of_the_batch_before_a_worker_starts(self):
		with patch.object(frappe, "enqueue"), patch.object(frappe, "publish_realtime") as publish:
			imports_api.start_imports(_files(2), project=self.project.name)
		sent = [call for call in publish.call_args_list if call.args[0].startswith("wikify_")]
		self.assertEqual(len(sent), 1)
		self.assertEqual(sent[0].args, ("wikify_project_imports_changed",))
		room = get_doc_room("Wikify Project", self.project.name)
		self.assertEqual(sent[0].kwargs, {"room": room, "after_commit": True})

	def test_import_count_tracks_the_batch(self):
		with patch.object(frappe, "enqueue"):
			imports_api.start_imports(_files(3), project=self.project.name)
		count = frappe.db.get_value("Wikify Project", self.project.name, "import_count")
		self.assertEqual(count, 3)

	def test_import_gets_a_webp_thumbnail_of_page_one(self):
		with patch.object(frappe, "enqueue"):
			[name] = imports_api.start_imports(_files(1), project=self.project.name)
		self.assertIsNone(frappe.db.get_value("Wikify Import", name, "thumbnail"))
		frappe.get_doc("Wikify Import", name).make_thumbnail()
		thumbnail = frappe.db.get_value("Wikify Import", name, "thumbnail")
		content = frappe.get_doc("File", {"file_url": thumbnail}).get_content()
		self.assertEqual(content[8:12], b"WEBP")

	def test_project_is_required(self):
		with patch.object(frappe, "enqueue"), self.assertRaises(frappe.ValidationError):
			imports_api.start_imports(_files(1), project="")

	def test_json_string_payload_parses(self):
		with patch.object(frappe, "enqueue"):
			names = imports_api.start_imports(json.dumps(_files(2)), project=self.project.name)
		self.assertEqual(len(names), 2)

	def test_blank_title_falls_back_to_the_filename(self):
		file_url = make_file("handbook.pdf")
		with patch.object(frappe, "enqueue"):
			names = imports_api.start_imports(
				[{"file_url": file_url, "title": ""}],
				project=self.project.name,
			)
		expected = file_url.rsplit("/", 1)[-1].removesuffix(".pdf")
		self.assertEqual(frappe.db.get_value("Wikify Import", names[0], "import_title"), expected)

	def test_empty_batch_is_rejected(self):
		with patch.object(frappe, "enqueue"), self.assertRaises(frappe.ValidationError):
			imports_api.start_imports([], project=self.project.name)

	def test_oversized_batch_is_rejected(self):
		files = _files(imports_api.MAX_BATCH + 1)
		with patch.object(frappe, "enqueue") as enqueue:
			with self.assertRaises(frappe.ValidationError):
				imports_api.start_imports(files, project=self.project.name)
			enqueue.assert_not_called()
		self.assertEqual(
			frappe.db.count("Wikify Import", {"project": self.project.name}),
			0,
		)

	def test_a_pdf_over_the_page_limit_is_rejected_before_any_import_is_made(self):
		short, long = make_file("short.pdf"), make_file("long.pdf", pages=3)
		with (
			self.change_settings("Wikify Settings", max_pdf_pages=2),
			patch.object(frappe, "enqueue") as enqueue,
		):
			with self.assertRaisesRegex(frappe.ValidationError, "has 3 pages. The limit is 2 pages"):
				imports_api.start_imports([{"file_url": short}, {"file_url": long}], self.project.name)
			with self.assertRaises(frappe.ValidationError):
				imports_api.start_import(long, "Long", project=self.project.name)
			with self.assertRaises(source_pdf.PdfRefusedError):
				self.insert_import(long)
			enqueue.assert_not_called()
		self.assertEqual(frappe.db.count("Wikify Import", {"project": self.project.name}), 0)

	def insert_import(self, file_url: str) -> Document:
		values = {"import_title": "Direct", "project": self.project.name, "pdf": file_url}
		return frappe.new_doc("Wikify Import", **values).insert()

	def test_a_pdf_that_cannot_be_read_is_refused(self):
		locked = pymupdf.open()
		locked.new_page()
		encryption = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "owner_pw": "owner"}
		for content, reason in (
			(locked.tobytes(user_pw="secret", **encryption), "has a password"),
			(b"%PDF-1.7 and nothing else", "is damaged and cannot be opened"),
		):
			# Frappe opens a .pdf at upload and stops most damaged ones, so this one is renamed later.
			file = frappe.new_doc("File", file_name="refused.txt", content=content, is_private=1).insert()
			file.db_set("file_name", "refused.pdf")
			with self.subTest(reason), self.assertRaisesRegex(source_pdf.PdfRefusedError, reason):
				self.insert_import(file.file_url)

		readable = locked.tobytes(user_pw="", **encryption)
		file = frappe.new_doc("File", file_name="no-printing.pdf", content=readable, is_private=1).insert()
		self.assertTrue(self.insert_import(file.file_url).name)

	def upload(self, file_name: str, content: bytes) -> Document:
		"""What Frappe's `upload_file` does before it calls our method."""
		uploaded = {"uploaded_file": content, "uploaded_filename": file_name}
		for name, value in uploaded.items():
			setattr(frappe.local, name, value)
			self.addCleanup(setattr, frappe.local, name, None)
		return imports_api.upload_pdf()

	def test_an_upload_that_is_not_a_readable_pdf_says_so_and_saves_nothing(self):
		real = make_pdf("Handbook", pages=3)
		files = frappe.db.count("File")
		for name, content in {
			"web page": b"<html>Sign in to download</html>",
			"empty": b"",
			"header only": b"%PDF-1.7\n" + bytes(range(256)),
			"first half": real[: len(real) // 2],
			"end cut off, which only the check of Frappe refuses": real[: int(len(real) * 0.97)],
		}.items():
			with (
				self.subTest(name),
				self.assertRaisesRegex(
					source_pdf.PdfRefusedError, "report.pdf is damaged or is not a real PDF. Upload"
				),
			):
				self.upload("report.pdf", content)
		self.assertEqual(frappe.db.count("File"), files)

	def test_a_good_pdf_with_too_many_links_is_not_called_damaged(self):
		document = pymupdf.open()
		document.new_page()
		document.set_toc([[1, f"Heading {number}", 1] for number in range(2000)])
		with self.assertRaisesRegex(source_pdf.PdfRefusedError, "has too many links"):
			self.upload("report.pdf", document.tobytes())

	def test_a_file_over_the_size_limit_is_never_called_damaged(self):
		limit = get_max_file_size()
		with self.assertRaises(MaxFileSizeReachedError):
			self.upload("report.pdf", b"x" * (limit + 1))

	def test_an_upload_keeps_the_messages_for_locked_and_long_pdfs(self):
		document = pymupdf.open()
		document.new_page()
		locked = document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
		with self.change_settings("Wikify Settings", max_pdf_pages=2):
			for content, reason in (
				(locked, "has a password"),
				(make_pdf("Long", pages=3), "has 3 pages. The limit is 2 pages"),
			):
				with self.subTest(reason), self.assertRaisesRegex(source_pdf.PdfRefusedError, reason):
					self.upload("report.pdf", content)

	def test_an_uploaded_pdf_is_private_and_ready_to_import(self):
		file = self.upload("handbook.pdf", make_pdf("Handbook"))
		self.assertTrue(file.is_private)
		with patch.object(frappe, "enqueue"):
			self.assertTrue(imports_api.start_import(file.file_url, "Handbook", self.project.name))

	def test_only_a_user_who_may_import_can_upload(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(make_role_user("wikify-user", WIKIFY_USER))
		with self.assertRaises(frappe.PermissionError):
			self.upload("handbook.pdf", make_pdf("Handbook"))

	def test_a_page_limit_of_zero_means_the_default(self):
		with (
			self.change_settings("Wikify Settings", max_pdf_pages=0),
			patch.object(frappe, "enqueue"),
		):
			name = imports_api.start_import(make_file("three.pdf", pages=3), "Three", self.project.name)
		self.assertTrue(frappe.db.exists("Wikify Import", name))

	def test_single_import_still_works(self):
		with patch.object(frappe, "enqueue") as enqueue:
			name = imports_api.start_import(make_file("one.pdf"), "One", project=self.project.name)
		self.assertIsInstance(name, str)
		self.assertEqual(frappe.db.get_value("Wikify Import", name, "import_title"), "One")
		self.assertEqual(enqueue.call_count, 1)

	def test_file_without_a_url_is_rejected(self):
		ok = {"file_url": make_file("ok.pdf"), "title": "Ok"}
		with patch.object(frappe, "enqueue") as enqueue:
			for bad in ({"title": "No URL"}, {"file_url": ["like", "%"], "title": "A filter"}):
				with self.assertRaisesRegex(frappe.ValidationError, "Every file needs a file_url"):
					imports_api.start_imports([ok, bad], project=self.project.name)
			enqueue.assert_not_called()
		self.assertEqual(frappe.db.count("Wikify Import", {"project": self.project.name}), 0)

	def test_a_url_with_no_file_behind_it_is_rejected(self):
		with patch.object(frappe, "enqueue") as enqueue:
			with self.assertRaises(frappe.PermissionError):
				imports_api.start_imports(
					[{"file_url": "/private/files/never-uploaded.pdf", "title": "Theirs"}],
					project=self.project.name,
				)
			enqueue.assert_not_called()
		self.assertEqual(frappe.db.count("Wikify Import", {"project": self.project.name}), 0)

	def test_one_unreadable_file_rejects_the_whole_batch(self):
		files = [*_files(2), {"file_url": "/private/files/never-uploaded.pdf", "title": "Theirs"}]
		with patch.object(frappe, "enqueue") as enqueue:
			with self.assertRaises(frappe.PermissionError):
				imports_api.start_imports(files, project=self.project.name)
			enqueue.assert_not_called()
		self.assertEqual(frappe.db.count("Wikify Import", {"project": self.project.name}), 0)

	def test_another_users_private_file_is_not_importable(self):
		file_url = make_file("private-to-admin.pdf")
		outsider = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"outsider-{frappe.generate_hash(length=6)}@example.com",
				"first_name": "Outsider",
			}
		).insert(ignore_permissions=True)

		frappe.set_user(outsider.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				source_pdf.assert_importable(file_url)
		finally:
			frappe.set_user("Administrator")

	def test_only_a_private_pdf_can_be_imported(self):
		public_pdf = frappe.get_doc("File", {"file_url": make_file("public.pdf")})
		public_pdf.is_private = 0
		public_pdf.save()
		text = upload_text("notes.txt")
		renamed = upload_text("renamed.txt")
		renamed.file_name = "renamed.pdf"
		renamed.save()

		for file, reason in (
			(public_pdf, "is a public file"),
			(text, "is not a PDF"),
			(renamed, "is not a PDF"),
		):
			values = {"import_title": "Refused", "project": self.project.name, "pdf": file.file_url}
			with self.subTest(file=file.file_name), patch.object(frappe, "enqueue") as enqueue:
				with self.assertRaisesRegex(frappe.ValidationError, reason):
					imports_api.start_import(file.file_url, "Refused", self.project.name)
				with self.assertRaisesRegex(frappe.ValidationError, reason):
					frappe.get_doc({"doctype": "Wikify Import", **values}).insert()
				enqueue.assert_not_called()

	def test_a_url_that_differs_only_in_case_is_another_file(self):
		theirs, own = self.make_files_that_differ_in_case()
		with patch.object(frappe, "enqueue"):
			with self.assertRaises(frappe.PermissionError):
				imports_api.start_import(theirs.file_url, "Theirs", self.project.name)
			name = imports_api.start_import(own.file_url, "Own", self.project.name)
		self.assertEqual(source_pdf.find_import_file(name).get_full_path(), own.get_full_path())

	def make_files_that_differ_in_case(self) -> tuple[Document, Document]:
		"""The other user's File is the newer one, so a plain lookup by URL finds it first."""
		stem = frappe.generate_hash(length=6)
		files = []
		self.addCleanup(frappe.set_user, "Administrator")
		for user, file_name, creation in (
			("wikify-user", f"Report-{stem}.pdf", "2026-01-02"),
			("wikify-manager", f"report-{stem}.pdf", "2026-01-01"),
		):
			frappe.set_user(make_role_user(user, WIKIFY_MANAGER))
			content = make_pdf(f"{user} {stem}")
			file = frappe.new_doc("File", file_name=file_name, content=content, is_private=1).insert()
			file.db_set("creation", creation, update_modified=False)
			files.append(file)
			frappe.set_user("Administrator")
		frappe.set_user(files[1].owner)
		return tuple(files)

	def test_two_imports_of_one_upload_each_keep_their_file(self):
		file_url = make_file("shared.pdf")
		with patch.object(frappe, "enqueue"):
			first, second = imports_api.start_imports([{"file_url": file_url}] * 2, self.project.name)
		frappe.db.set_value("Wikify Import", first, "status", "Failed")
		frappe.delete_doc("Wikify Import", first)
		file = source_pdf.find_import_file(second)
		self.assertEqual((file.attached_to_name, file.file_url), (second, file_url))
		self.assertTrue(source_pdf.is_pdf(file))

	def test_an_import_does_not_take_a_later_file_at_the_same_url(self):
		frappe.set_user(make_role_user("wikify-manager", WIKIFY_MANAGER))
		self.addCleanup(frappe.set_user, "Administrator")
		file_url = make_file("reused.pdf")
		with patch.object(frappe, "enqueue"):
			name = imports_api.start_import(file_url, "Reused", self.project.name)
		file = source_pdf.find_import_file(name)
		self.assertEqual((file.attached_to_name, file.file_url), (name, file_url))

		# The owner of the import can read the later file, and it must still not be used.
		file.delete()
		later = frappe.get_doc("File", {"file_url": make_file("later.pdf")})
		later.db_set("file_url", file_url)
		self.assertEqual(source_pdf.find_readable_file(file_url).name, later.name)
		self.assertIsNone(source_pdf.find_import_file(name))

	def test_the_patch_attaches_the_pdf_of_an_older_import(self):
		with patch.object(frappe, "enqueue"):
			name = imports_api.start_import(make_file("older.pdf"), "Older", self.project.name)
		file = source_pdf.find_import_file(name)
		file.db_set({"attached_to_doctype": None, "attached_to_name": None, "attached_to_field": None})
		self.assertIsNone(source_pdf.find_import_file(name))
		for _run in range(2):
			attach_import_pdfs.execute()
			self.assertEqual(source_pdf.find_import_file(name).name, file.name)

	def test_a_pdf_attached_in_desk_is_not_copied(self):
		file_url = make_file("desk.pdf")
		upload = frappe.get_doc("File", {"file_url": file_url})
		upload.db_set({"attached_to_doctype": "Wikify Import", "attached_to_name": "new-wikify-import-abc"})
		with patch.object(frappe, "enqueue"):
			name = imports_api.start_import(file_url, "Desk", self.project.name)
		self.assertEqual(source_pdf.find_import_file(name).name, upload.name)

	def make_import(self, status: str) -> str:
		source_document = (
			frappe.get_doc({"doctype": "Source Document", "title": "Retry Test"})
			.insert(ignore_permissions=True)
			.name
		)
		return (
			frappe.get_doc(
				{
					"doctype": "Wikify Import",
					"import_title": "Retry Test Import",
					"project": self.project.name,
					"pdf": "/private/files/x.pdf",
					"source_document": source_document,
					"status": status,
					"error": "The background job stopped before finishing.",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def test_retry_keeps_cached_source_document_to_resume(self):
		name = self.make_import("Failed")
		old_document = frappe.db.get_value("Wikify Import", name, "source_document")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue") as enqueue,
		):
			imports_api.retry(name)

		status, error, document, started_at = frappe.db.get_value(
			"Wikify Import", name, ["status", "error", "source_document", "started_at"]
		)
		self.assertEqual((status, error, document, started_at), ("Processing", None, old_document, None))
		self.assertTrue(frappe.db.exists("Source Document", old_document))
		self.assertEqual(enqueue.call_args.args[0], "wikify.jobs.parse.run")
		self.assertEqual(enqueue.call_args.kwargs["job_id"], import_job_id(name))

	def test_every_upload_copies_the_project_defaults_and_retry_keeps_the_values(self):
		department, finance, academic = self.make_department()
		set_values(self.project.name, department, [finance], PROJECT)
		with patch.object(frappe, "enqueue"):
			single = imports_api.start_import(make_file("handbook.pdf"), "", self.project.name)
			batch = imports_api.start_imports(_files(2), project=self.project.name)
		copied = {department: [finance]}
		self.assertEqual(get_values([single, *batch]), dict.fromkeys([single, *batch], copied))

		set_values(single, department, [])
		set_values(self.project.name, department, [academic], PROJECT)
		for name in (single, batch[0]):
			frappe.db.set_value("Wikify Import", name, "status", "Failed")
			with (
				patch.object(imports_api, "is_job_enqueued", return_value=False),
				patch.object(frappe, "enqueue"),
			):
				imports_api.retry(name)

		self.assertEqual(get_values([single, batch[0]]), {batch[0]: copied})

	def make_department(self) -> tuple[str, str, str]:
		label = f"Department {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Wikify Filter", "label": label, "set_on_project": 1}).insert()
		values = [
			frappe.get_doc({"doctype": "Wikify Category", "filter": label, "label": value}).insert().name
			for value in ("Finance", "Academic Affairs")
		]
		return label, *values

	def test_retry_is_only_for_a_failed_import(self):
		for status in ("Processing", "In Review", "Published"):
			name = self.make_import(status)
			with (
				patch.object(imports_api, "is_job_enqueued", return_value=False),
				patch.object(frappe, "enqueue") as enqueue,
				self.assertRaises(frappe.ValidationError),
			):
				imports_api.retry(name)
			enqueue.assert_not_called()
			self.assertEqual(frappe.db.get_value("Wikify Import", name, "status"), status)

	def test_retry_refuses_while_the_import_job_is_running(self):
		name = self.make_import("Failed")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=True),
			patch.object(frappe, "enqueue") as enqueue,
			self.assertRaises(frappe.ValidationError),
		):
			imports_api.retry(name)

		enqueue.assert_not_called()

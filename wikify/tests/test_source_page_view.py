# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""What the PDF pane reads of a page: its image size and its text."""

from __future__ import annotations

from pathlib import Path

import frappe
import pymupdf
from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype
from frappe.tests import IntegrationTestCase

from wikify.api.wiki import get_source_page_text
from wikify.engine import pdf_utils, store
from wikify.patches.v1_11 import backfill_page_image_sizes
from wikify.roles import WIKIFY_USER
from wikify.tests._projects import make_project, make_role_user


def make_png(width: int, height: int) -> bytes:
	return pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height)).tobytes("png")


def make_page(project: str, markdown: str, png: bytes = b"no image") -> tuple[str, str]:
	document = store.create_document("Page view", project=project)
	return document, store.add_page(document, 1, "text", png, markdown)


class TestPageImageSize(IntegrationTestCase):
	def size_of(self, page: str) -> tuple[int, int]:
		return frappe.db.get_value("Source Page", page, ["image_width", "image_height"])

	def test_a_new_page_keeps_the_size_of_its_image(self):
		_, page = make_page(make_project(), "Text", make_png(30, 20))
		self.assertEqual(self.size_of(page), (30, 20))

	def test_a_file_that_is_no_png_has_no_size(self):
		self.assertEqual(pdf_utils.png_size(b"no image"), (0, 0))
		self.assertEqual(pdf_utils.png_size(pdf_utils.PNG_SIGNATURE), (0, 0))

	def test_the_patch_fills_old_pages_and_skips_a_missing_file(self):
		project = make_project()
		_, page = make_page(project, "Text", make_png(31, 21))
		_, lost = make_page(project, "Text", make_png(32, 22))
		for name in (page, lost):
			frappe.db.set_value("Source Page", name, {"image_width": 0, "image_height": 0})
		lost_url = frappe.db.get_value("Source Page", lost, "image")
		Path(frappe.get_doc("File", {"file_url": lost_url}).get_full_path()).unlink()

		backfill_page_image_sizes.execute()
		self.assertEqual(self.size_of(page), (31, 21))
		self.assertEqual(self.size_of(lost), (0, 0))


class TestSourcePageText(IntegrationTestCase):
	def test_the_corrected_text_wins_over_the_first_parse(self):
		document, page = make_page(make_project(), "| A | B |\n|---|---|\n| 1 | 2 |")
		self.assertIn("<table", get_source_page_text(document, 1))
		frappe.db.set_value("Source Page", page, "canonical_markdown", "Corrected")
		self.assertIn("Corrected", get_source_page_text(document, 1))

	def test_a_page_of_a_hidden_project_looks_like_a_missing_page(self):
		user = make_role_user("wikify-user", WIKIFY_USER)
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", user)
		self.addCleanup(frappe.set_user, "Administrator")
		project = make_project("Granted")
		own, _ = make_page(project, "Own text")
		hidden, _ = make_page(make_project("Hidden"), "Secret")
		add_user_permission("Wikify Project", project, user, ignore_permissions=True)

		frappe.set_user(user)
		self.assertIn("Own text", get_source_page_text(own, 1))
		messages = []
		for document, page_no in ((hidden, 1), (own, 2)):
			frappe.clear_messages()
			with self.assertRaises(frappe.DoesNotExistError) as raised:
				get_source_page_text(document, page_no)
			messages.append(str(raised.exception))
		self.assertEqual(messages, ["Page 1 not found.", "Page 2 not found."])

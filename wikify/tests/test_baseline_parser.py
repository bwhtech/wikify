# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
import tempfile

import pymupdf
from frappe.tests import IntegrationTestCase

from wikify.engine.parsers.pymupdf import close_linked_styles, parse_page, restore_cell_spaces

PAGE_TEXT = "angry with a person, at a thing\ndiscuss the plan (no about)\nBolder bold ital"


class TestRestoreCellSpaces(IntegrationTestCase):
	def test_spaces_return_around_styled_spans(self):
		row = "|angry**with**a person,**at**a thing|discuss the plan (no_about_)|"
		self.assertEqual(
			restore_cell_spaces(row, PAGE_TEXT),
			"|angry **with** a person, **at** a thing|discuss the plan (no _about_)|",
		)

	def test_a_closing_and_opening_run_splits_between_them(self):
		self.assertEqual(restore_cell_spaces("|**bold**_ital_|", PAGE_TEXT), "|**bold** _ital_|")

	def test_style_change_inside_a_word_stays_joined(self):
		self.assertEqual(restore_cell_spaces("|**Bold**er|", PAGE_TEXT), "|**Bold**er|")

	def test_text_outside_tables_is_left_alone(self):
		self.assertEqual(restore_cell_spaces("angry**with**a", PAGE_TEXT), "angry**with**a")


class TestLinksInStyledText(IntegrationTestCase):
	def parse(self, html: str) -> str:
		with tempfile.NamedTemporaryFile(suffix=".pdf") as file, pymupdf.open() as document:
			document.new_page().insert_htmlbox((72, 72, 520, 300), html)
			file.write(document.tobytes())
			file.flush()
			return parse_page(file.name, 1).strip()

	def test_underline_closes_after_links(self):
		link = '<br><a href="mailto:{0}@example.com">{0}@example.com</a><br>'
		self.assertEqual(
			self.parse(
				f"<p><u>Write to </u>{link.format('a')}<u>or </u>{link.format('b')}before the visit.</p>"
			),
			"<u>Write to [a@example.com](mailto:a@example.com) or [b@example.com](mailto:b@example.com)</u>"
			" before the visit.",
		)

	def test_italic_closes_after_a_link(self):
		link = '<br><a href="mailto:a@example.com" style="text-decoration:none"><i>Asha</i></a><br>'
		self.assertEqual(
			self.parse(f"<p><i>Write to </i>{link}before the visit to the clinic.</p>"),
			"_Write to [Asha](mailto:a@example.com)_ before the visit to the clinic.",
		)

	def test_only_the_outer_style_closes_after_a_nested_one(self):
		self.assertEqual(
			close_linked_styles("**<u>Write</u> to [Asha](mailto:a_b@example.com) before **noon**"),
			"**<u>Write</u> to [Asha](mailto:a_b@example.com)** before **noon**",
		)

	def test_closed_styles_and_plain_links_are_left_alone(self):
		line = "<u>[a](https://example.com/a_b) or b</u> **[c](https://example.com)** some_name [d](https://d.com)"
		self.assertEqual(close_linked_styles(line), line)

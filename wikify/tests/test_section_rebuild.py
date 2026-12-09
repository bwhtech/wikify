# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

"""Rebuilding one section's markdown from its pages, and finding the sections that
cover a page. Review fixes and RAG invalidation both rely on these."""

import frappe
from frappe.tests import IntegrationTestCase

from wikify.engine import store
from wikify.engine.loader.sectionizer import Section
from wikify.engine.sectionize import (
	rebuild_section_markdown,
	sections_covering_page,
)
from wikify.tests import _cleanup


def _add_page(source_document: str, page_no: int, canonical: str) -> str:
	"""A Source Page row without the rendered-PNG File (File inserts trip the test-mode
	global-search assertion in this environment; content tools never touch the image)."""
	page = frappe.new_doc("Source Page")
	page.source_document = source_document
	page.page_no = page_no
	page.kind = "text"
	page.baseline_markdown = f"baseline page {page_no}"
	page.insert(ignore_permissions=True)
	store.set_canonical(page.name, canonical, 0.9, "cleanup")
	return page.name


def _sec(title, level, path, p_start, p_end, markdown=None):
	return Section(
		title=title,
		level=level,
		hierarchy_path=path,
		page_start=p_start,
		page_end=p_end,
		markdown=markdown if markdown is not None else f"body of {title}",
	)


class TestSectionRebuild(IntegrationTestCase):
	def setUp(self):
		self.sd = frappe.get_doc(
			{"doctype": "Source Document", "title": "Content Test", "page_count": 4}
		).insert(ignore_permissions=True)
		# Pages 1-4 with canonical markdown.
		self.pages = {n: _add_page(self.sd.name, n, f"canonical page {n}") for n in range(1, 5)}
		# Alpha owns pages 1-2 exclusively; Beta and Gamma share boundary page 3.
		store.replace_sections(
			self.sd.name,
			[
				_sec("1. Alpha", 1, ["1. Alpha"], 1, 2, "old alpha | broken | table"),
				_sec("2. Beta", 1, ["2. Beta"], 3, 3, "beta body"),
				_sec("3. Gamma", 1, ["3. Gamma"], 3, 4, "gamma body"),
			],
		)
		self.addCleanup(_cleanup.delete_document, self.sd.name)

	def _rows(self):
		return {
			r.title: r
			for r in frappe.get_all(
				"Source Section",
				filters={"source_document": self.sd.name},
				fields=[
					"name",
					"title",
					"markdown",
					"lft",
					"rgt",
					"level",
					"parent_source_section",
					"wiki_document",
				],
			)
		}

	def _name(self, title):
		return self._rows()[title].name

	def test_sections_covering_page_returns_deepest_and_boundaries(self):
		owners = sections_covering_page(self.sd.name, 1)
		self.assertEqual([o.title for o in owners], ["1. Alpha"])
		owners = sections_covering_page(self.sd.name, 3)
		self.assertEqual(sorted(o.title for o in owners), ["2. Beta", "3. Gamma"])

	def test_rebuild_section_markdown_single_owner(self):
		before = {t: (r.lft, r.rgt, r.level) for t, r in self._rows().items()}
		res = rebuild_section_markdown(self._name("1. Alpha"))
		self.assertEqual(res["overlaps"], [])
		md = self._rows()["1. Alpha"].markdown
		self.assertIn("canonical page 1", md)
		self.assertIn("canonical page 2", md)
		after = {t: (r.lft, r.rgt, r.level) for t, r in self._rows().items()}
		self.assertEqual(before, after)  # tree untouched

	def test_rebuild_drops_the_section_own_heading(self):
		store.set_canonical(self.pages[1], "# **1. Alpha**\n\nalpha intro", 0.9, "cleanup")
		rebuild_section_markdown(self._name("1. Alpha"))
		md = self._rows()["1. Alpha"].markdown
		self.assertEqual(md, "alpha intro\n\ncanonical page 2")

	def test_rebuild_reports_boundary_overlap(self):
		res = rebuild_section_markdown(self._name("3. Gamma"))
		self.assertEqual([o["title"] for o in res["overlaps"]], ["2. Beta"])

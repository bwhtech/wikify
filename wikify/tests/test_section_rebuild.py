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

	def test_rebuild_of_picture_pages_leaves_out_the_running_header_of_the_document(self):
		chart = "![Chart](/private/files/{0}.png)"
		for number, body in {1: chart, 2: chart, 3: "Words on page {0}", 4: "Words on page {0}"}.items():
			markdown = f"ACME MANUAL\n\n{body.format(number)}"
			store.set_canonical(self.pages[number], markdown, 0.9, "cleanup")
		rebuild_section_markdown(self._name("1. Alpha"))
		charts = "\n\n".join(chart.format(number) for number in (1, 2))
		self.assertEqual(self._rows()["1. Alpha"].markdown, charts)

	def test_new_readings_leave_out_a_running_header_that_the_old_text_did_not_have(self):
		store.replace_sections(self.sd.name, [_sec("1. Scan", 1, ["1. Scan"], 1, 4)])
		readings = {number: f"ACME MANUAL\n\nTopic {number}" for number in self.pages}
		rebuilt = rebuild_section_markdown(self._name("1. Scan"), dry_run=True, overrides=readings)
		self.assertEqual(rebuilt["markdown"], "\n\n".join(f"Topic {number}" for number in self.pages))

	def test_a_new_reading_of_one_page_keeps_the_text_of_the_same_pages(self):
		form = "Name:\n\nReason:\n\nSign here"
		for page in self.pages.values():
			store.set_canonical(page, form, 0.9, "cleanup")
		store.replace_sections(self.sd.name, [_sec("1. Form", 1, ["1. Form"], 1, 4)])
		new_reading = form.replace("Reason", "Reasons")
		rebuilt = rebuild_section_markdown(self._name("1. Form"), dry_run=True, overrides={2: new_reading})
		self.assertEqual(rebuilt["markdown"], "\n\n".join([form, new_reading, form, form]))

		store.set_canonical(self.pages[2], new_reading, 0.9, "cleanup")
		self.assertEqual(rebuild_section_markdown(self._name("1. Form"), dry_run=True), rebuilt)

	def test_rebuild_drops_the_headings_of_the_parent_groups(self):
		store.replace_sections(
			self.sd.name,
			[
				_sec("6. ACCESS", 1, ["6. ACCESS"], 1, 2, ""),
				_sec("6.1 The Service", 2, ["6. ACCESS", "6.1 The Service"], 1, 2, ""),
				_sec("6.1.1 Opd\u2019s", 3, ["6. ACCESS", "6.1 The Service", "6.1.1 Opd\u2019s"], 1, 1),
				_sec("6.1.2 Triage", 3, ["6. ACCESS", "6.1 The Service", "6.1.2 Triage"], 2, 2),
			],
		)
		page = "# 6. ACCESS\n\n## 6.1 THE SERVICE\n\n### 6.1.1 Opd's\n\n### Out Patient\n\nintro"
		store.set_canonical(self.pages[1], page, 0.9, "cleanup")
		rebuild_section_markdown(self._name("6.1.1 Opd\u2019s"))
		self.assertEqual(self._rows()["6.1.1 Opd\u2019s"].markdown, "### Out Patient\n\nintro")

	def test_rebuild_reports_boundary_overlap(self):
		res = rebuild_section_markdown(self._name("3. Gamma"))
		self.assertEqual([o["title"] for o in res["overlaps"]], ["2. Beta"])

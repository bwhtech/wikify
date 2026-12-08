# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.tests.utils import FrappeTestCase

from wikify.agent.context import Ctx
from wikify.agent.tools.read import (
	_list_section_types,
	_read_page,
	_search_sections,
)
from wikify.agent.tools.wiki import _read_wiki_tree
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.tests import _cleanup
from wikify.tests.test_ask_history import make_project


def _sec(title, level, path, p_start, p_end):
	return Section(
		title=title,
		level=level,
		hierarchy_path=path,
		page_start=p_start,
		page_end=p_end,
		markdown=f"body of {title}",
	)


class TestAgent(FrappeTestCase):
	def setUp(self):
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Agent Test"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(_cleanup.delete_document, self.sd.name)
		store.replace_sections(
			self.sd.name,
			[
				_sec("1. Alpha", 1, ["1. Alpha"], 1, 2),
				_sec("1.1 Alpha-One", 2, ["1. Alpha", "1.1 Alpha-One"], 1, 1),
				_sec("2. Beta", 1, ["2. Beta"], 3, 3),
			],
		)
		self.project = make_project("Agent Test")
		self.addCleanup(_cleanup.delete_project, self.project)
		frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Agent Test",
				"project": self.project,
				"pdf": "/files/agent.pdf",
				"status": "In Review",
				"source_document": self.sd.name,
			}
		).insert(ignore_permissions=True)
		space = generate_wiki(
			self.sd.name,
			new_space={"space_name": "Agent Test", "route": "agent-test-" + frappe.generate_hash(length=8)},
		)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, space)
		frappe.db.set_value("Wikify Import", {"source_document": self.sd.name}, "wiki_space", space)

	def test_read_wiki_tree_renders_hierarchy(self):
		ctx = Ctx(source_document=self.sd.name)
		out = _read_wiki_tree(ctx, {})
		self.assertIn("1. Alpha", out)
		self.assertIn("  1.1 Alpha-One".strip(), out)
		self.assertIn("[p.1-2]", out)

	def test_read_wiki_tree_without_document_says_so(self):
		ctx = Ctx()
		out = _read_wiki_tree(ctx, {})
		self.assertIn("not found", out)

	def test_an_import_id_names_its_document(self):
		import_name = frappe.db.get_value("Wikify Import", {"source_document": self.sd.name})
		self.assertIn("1. Alpha", _read_wiki_tree(Ctx(), {"source_document": import_name}))

	def _first_section(self):
		return frappe.get_all(
			"Source Section", filters={"source_document": self.sd.name}, order_by="lft asc", limit=1
		)[0].name

	def test_read_page_uses_attached_document(self):
		frappe.get_doc(
			{
				"doctype": "Source Page",
				"source_document": self.sd.name,
				"page_no": 1,
				"verdict": "pass",
				"canonical_markdown": "Canonical page one body.",
			}
		).insert(ignore_permissions=True)
		ctx = Ctx(source_document=self.sd.name)
		out = _read_page(ctx, {"page_no": 1})
		self.assertIn("Canonical page one body.", out)
		self.assertIn("Page 1", out)

	def _make_type(self, **kwargs):
		tname = f"t_{frappe.generate_hash(length=6)}"
		kwargs.setdefault("label", f"Test Type {tname}")
		doc = frappe.get_doc({"doctype": "Section Type", "type_name": tname, **kwargs}).insert(
			ignore_permissions=True
		)
		self.addCleanup(frappe.db.delete, "Section Type", {"name": tname})
		return doc

	def test_list_section_types_lists_taxonomy(self):
		st = self._make_type()
		out = _list_section_types(Ctx(), {})
		self.assertIn(st.type_name, out)

	def test_search_sections_by_type_spans_documents(self):
		st = self._make_type()
		name = self._first_section()
		frappe.db.set_value("Source Section", name, "section_type", st.type_name)
		out = _search_sections(Ctx(), {"section_type": st.type_name})
		self.assertIn("1. Alpha", out)
		self.assertIn(self.sd.name, out)

	def test_explicit_bad_document_falls_back_to_attached(self):
		ctx = Ctx(source_document=self.sd.name)
		out = _read_wiki_tree(ctx, {"source_document": f"Agent Test ({self.sd.name})"})
		self.assertIn("1. Alpha", out)


class TestSearchSectionsRecall(FrappeTestCase):
	def setUp(self):
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Recall Test"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(_cleanup.delete_document, self.sd.name)
		self.section_type = self._make_type(
			label=f"Staff Roles {frappe.generate_hash(length=6)}",
			description="Job descriptions and role profiles — one section per post.",
		)
		titles = [
			"Job Description — Ward Sister",
			"Job Description — Staff Nurse (Band 5)",
			"Job Description — Healthcare Assistant",
		]
		store.replace_sections(
			self.sd.name,
			[_sec("Roles and Responsibilities", 1, ["Roles and Responsibilities"], 1, 1)]
			+ [
				_sec(title, 2, ["Roles and Responsibilities", title], page, page)
				for page, title in enumerate(titles, start=2)
			],
		)
		for row in frappe.get_all(
			"Source Section", filters={"source_document": self.sd.name, "level": 2}, pluck="name"
		):
			frappe.db.set_value("Source Section", row, "section_type", self.section_type.type_name)

	def _make_type(self, **kwargs):
		type_name = f"t_{frappe.generate_hash(length=6)}"
		kwargs.setdefault("label", f"Test Type {type_name}")
		doc = frappe.get_doc({"doctype": "Section Type", "type_name": type_name, **kwargs}).insert(
			ignore_permissions=True
		)
		self.addCleanup(_cleanup.delete_section_type, type_name)
		return doc

	def _search(self, **args):
		return _search_sections(Ctx(), args)

	def test_plural_query_matches_singular_titles(self):
		out = self._search(section_type=self.section_type.type_name, query="job descriptions")
		self.assertIn("Ward Sister", out)
		self.assertIn("Staff Nurse", out)
		self.assertIn("Healthcare Assistant", out)
		self.assertNotIn("no sections", out.lower())

	def test_unmatched_query_returns_everything_and_says_so(self):
		out = self._search(section_type=self.section_type.type_name, query="aardvark husbandry")
		self.assertIn("IGNORED", out)
		self.assertIn("3 section(s)", out)
		self.assertIn("Ward Sister", out)

	def test_empty_type_reads_as_empty_not_as_a_filter_miss(self):
		empty_type = self._make_type()
		out = self._search(section_type=empty_type.type_name, source_document=self.sd.name)
		self.assertIn("no sections in", out)
		self.assertIn(self.section_type.type_name, out)

	def test_project_title_resolves_to_its_id(self):
		project = frappe.get_doc(
			{"doctype": "Wikify Project", "project_name": f"Recall Corpus {frappe.generate_hash(length=6)}"}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_project, project.name)
		frappe.db.set_value("Source Document", self.sd.name, "project", project.name)

		out = self._search(section_type=self.section_type.type_name, project=project.project_name)
		self.assertIn(project.name, out)
		self.assertIn("Ward Sister", out)

	def test_unresolvable_project_says_the_scope_was_dropped(self):
		out = self._search(section_type=self.section_type.type_name, project="No Such Corpus")
		self.assertIn("matches no project", out)
		self.assertIn("Ward Sister", out)

	def test_unknown_type_names_near_matches(self):
		out = self._search(section_type="job_description")
		self.assertIn("not a Section Type", out)
		self.assertIn(self.section_type.type_name, out)

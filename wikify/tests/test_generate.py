# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from itertools import pairwise
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.nestedset import get_descendants_of
from wiki.frappe_wiki.doctype.wiki_document.wiki_document import get_landing_page_for_route

from wikify.api import imports as imports_api
from wikify.engine import generate_wiki, preview_wiki, store
from wikify.engine.generate import DATA_MAX_LENGTH, sync_section
from wikify.engine.loader.sectionizer import Section
from wikify.engine.loader.wiki import rewrite_page_refs, slugify
from wikify.jobs import generate as generate_job
from wikify.tests import _cleanup
from wikify.tests._projects import get_or_create_project


def _sec(title, level, path, p_start, p_end, markdown=None):
	return Section(
		title=title,
		level=level,
		hierarchy_path=path,
		page_start=p_start,
		page_end=p_end,
		markdown=markdown if markdown is not None else f"body of {title}",
	)


class TestWikiGenerate(FrappeTestCase):
	def setUp(self):
		self._spaces: set[str] = set()
		self.project = None
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Gen Test", "page_count": 5}).insert(
			ignore_permissions=True
		)
		store.replace_sections(
			self.sd.name,
			[
				_sec("1. Intro", 1, ["1. Intro"], 1, 3, "overview"),
				_sec("1.1 Purpose", 2, ["1. Intro", "1.1 Purpose"], 1, 1),
				_sec(
					"1.2 Scope",
					2,
					["1. Intro", "1.2 Scope"],
					2,
					2,
					"In scope. See page 5 for details. Williams p820 is external.",
				),
				_sec("2. Appendix", 1, ["2. Appendix"], 4, 5, "appendix body"),
			],
		)
		self._space_route = "gen-test-" + frappe.generate_hash(length=8)

	def tearDown(self):
		for space in self._spaces:
			root = frappe.db.get_value("Wiki Space", space, "root_group")
			if root:
				names = frappe.get_all(
					"Wiki Document",
					filters={
						"name": [
							"in",
							[root, *get_descendants_of("Wiki Document", root, ignore_permissions=True)],
						]
					},
					order_by="lft desc",
					pluck="name",
				)
				for n in names:
					frappe.delete_doc("Wiki Document", n, ignore_permissions=True, force=True)
			frappe.delete_doc("Wiki Space", space, ignore_permissions=True, force=True)
		_cleanup._delete_document_rows(self.sd.name)
		if self.project:
			frappe.db.delete("Wikify Project", self.project)
		# nosemgrep
		frappe.db.commit()

	def _generate(self, **kwargs):
		if "wiki_space" not in kwargs and "new_space" not in kwargs:
			kwargs["new_space"] = {"space_name": "Gen Test Wiki", "route": self._space_route}
		res = generate_wiki(self.sd.name, **kwargs)
		self._spaces.add(res["space"])
		return res

	def _docs_under(self, root_group):
		names = [root_group, *get_descendants_of("Wiki Document", root_group, ignore_permissions=True)]
		return {
			r.name: r
			for r in frappe.get_all(
				"Wiki Document",
				filters={"name": ["in", names]},
				fields=[
					"name",
					"title",
					"is_group",
					"route",
					"content",
					"parent_wiki_document",
					"sort_order",
					"is_published",
				],
			)
		}

	def _by_title(self, root_group):
		return {r.title: r for r in self._docs_under(root_group).values()}

	def test_structure_mirrors_tree(self):
		res = self._generate()
		self.assertEqual(res["pages"], 3)
		self.assertEqual(res["groups"], 1)

		docs = self._by_title(res["root_group"])
		root = docs["Gen Test"]
		self.assertEqual(root.is_group, 1)
		self.assertEqual(root.route, f"{self._space_route}/{slugify('Gen Test')}-{self.sd.name}")

		intro = docs["1. Intro"]
		self.assertEqual(intro.is_group, 1)
		self.assertEqual(intro.parent_wiki_document, root.name)

		purpose, scope = docs["1.1 Purpose"], docs["1.2 Scope"]
		self.assertEqual(purpose.is_group, 0)
		self.assertEqual(purpose.parent_wiki_document, intro.name)
		self.assertLess(purpose.sort_order, scope.sort_order)
		scope_section = frappe.db.get_value(
			"Source Section", {"title": "1.2 Scope", "source_document": self.sd.name}, "name"
		)
		self.assertEqual(scope.route, f"{root.route}/{slugify('1.2 Scope')}-{scope_section}")
		self.assertEqual(docs["2. Appendix"].parent_wiki_document, root.name)
		self.assertTrue(all(d.is_published for d in docs.values()))

	def test_back_links_and_space_persisted(self):
		res = self._generate()
		secs = {
			s.title: s.wiki_document
			for s in frappe.get_all(
				"Source Section",
				filters={"source_document": self.sd.name},
				fields=["title", "wiki_document"],
			)
		}
		self.assertTrue(all(secs.values()))
		sd = frappe.db.get_value(
			"Source Document", self.sd.name, ["wiki_space", "wiki_root_group", "status"], as_dict=True
		)
		self.assertEqual(sd.wiki_space, res["space"])
		self.assertEqual(sd.wiki_root_group, res["root_group"])
		self.assertEqual(sd.status, "Wiki-Generated")

	def test_internal_page_ref_becomes_link_external_stays_text(self):
		res = self._generate()
		self.assertEqual(res["links"], 1)
		docs = self._by_title(res["root_group"])
		scope_content = docs["1.2 Scope"].content
		appendix_route = docs["2. Appendix"].route
		self.assertIn(f"](/{appendix_route})", scope_content)
		self.assertIn("Williams p820", scope_content)
		self.assertNotIn("](/", docs["2. Appendix"].content or "")

	def test_rewrite_helper_pure(self):
		md = "See page 3 and p.99 and Williams p820."
		out, n = rewrite_page_refs(md, page_count=10, route_for_page=lambda x: f"r/{x}")
		self.assertEqual(n, 1)
		self.assertIn("](/r/3)", out)
		self.assertIn("Williams p820", out)

	def test_regenerate_updates_in_place(self):
		res1 = self._generate()
		first_purpose = frappe.db.get_value(
			"Source Section", {"title": "1.1 Purpose", "source_document": self.sd.name}, "wiki_document"
		)
		count1 = len(self._docs_under(res1["root_group"]))

		res2 = generate_wiki(self.sd.name, wiki_space=res1["space"])
		self.assertEqual(res1["root_group"], res2["root_group"])
		again_purpose = frappe.db.get_value(
			"Source Section", {"title": "1.1 Purpose", "source_document": self.sd.name}, "wiki_document"
		)
		self.assertEqual(first_purpose, again_purpose)
		self.assertEqual(len(self._docs_under(res2["root_group"])), count1)

	def test_regenerate_drops_excluded_section(self):
		res1 = self._generate()
		appendix = frappe.db.get_value(
			"Source Section", {"title": "2. Appendix", "source_document": self.sd.name}, "name"
		)
		appendix_wiki = frappe.db.get_value("Source Section", appendix, "wiki_document")
		self.assertTrue(frappe.db.exists("Wiki Document", appendix_wiki))

		frappe.db.set_value("Source Section", appendix, "include_in_wiki", 0)
		res2 = generate_wiki(self.sd.name, wiki_space=res1["space"])
		self.assertFalse(frappe.db.exists("Wiki Document", appendix_wiki))
		self.assertIn(res2["deleted"], (1,))
		self.assertIsNone(frappe.db.get_value("Source Section", appendix, "wiki_document"))
		self.assertNotIn("2. Appendix", self._by_title(res1["root_group"]))

	def test_regenerate_after_rename_updates_route(self):
		res1 = self._generate()
		purpose = frappe.db.get_value(
			"Source Section", {"title": "1.1 Purpose", "source_document": self.sd.name}, "name"
		)
		frappe.db.set_value("Source Section", purpose, "title", "1.1 Goals")
		res2 = generate_wiki(self.sd.name, wiki_space=res1["space"])
		docs = self._by_title(res2["root_group"])
		self.assertIn("1.1 Goals", docs)
		self.assertTrue(docs["1.1 Goals"].route.endswith(f"{slugify('1.1 Goals')}-{purpose}"))

	def test_group_body_shows_as_its_first_page(self):
		res = self._generate()
		docs = self._by_title(res["root_group"])
		intro, overview = docs["1. Intro"], docs["Overview"]
		self.assertEqual(intro.content, "")
		self.assertEqual(overview.is_group, 0)
		self.assertEqual(overview.parent_wiki_document, intro.name)
		self.assertEqual(overview.content, "overview")
		self.assertLess(overview.sort_order, docs["1.1 Purpose"].sort_order)
		self.assertEqual(get_landing_page_for_route(intro.route)["route"], overview.route)

		intro_section = frappe.db.get_value(
			"Source Section", {"title": "1. Intro", "source_document": self.sd.name}, "name"
		)
		frappe.db.set_value("Source Section", intro_section, "markdown", "edited overview")
		self.assertTrue(sync_section(intro_section)["synced"])
		self.assertEqual(frappe.db.get_value("Wiki Document", overview.name, "content"), "edited overview")

	def test_regenerate_keeps_the_overview_and_drops_it_once_the_group_body_is_gone(self):
		res = self._generate()
		overview = self._by_title(res["root_group"])["Overview"].name
		generate_wiki(self.sd.name, wiki_space=res["space"])
		self.assertEqual(self._by_title(res["root_group"])["Overview"].name, overview)

		frappe.db.set_value(
			"Source Section", {"title": "1. Intro", "source_document": self.sd.name}, "markdown", ""
		)
		generate_wiki(self.sd.name, wiki_space=res["space"])
		docs = self._by_title(res["root_group"])
		self.assertNotIn("Overview", docs)
		self.assertIn("## Contents", docs["1. Intro"].content)

	def test_contents_page_is_built_when_the_pdf_prints_none(self):
		res = self._generate()
		docs = self._by_title(res["root_group"])
		contents = docs["Contents"]
		self.assertEqual(contents.is_group, 0)
		self.assertEqual(contents.parent_wiki_document, res["root_group"])
		self.assertLess(contents.sort_order, docs["1. Intro"].sort_order)
		self.assertIn(f"- [1. Intro](/{docs['1. Intro'].route}) — pp. 1-3", contents.content)
		self.assertIn(f"  - [1.2 Scope](/{docs['1.2 Scope'].route}) — p. 2", contents.content)
		self.assertEqual(get_landing_page_for_route(docs["Gen Test"].route)["route"], contents.route)

		generate_wiki(self.sd.name, wiki_space=res["space"])
		self.assertEqual(self._by_title(res["root_group"])["Contents"].name, contents.name)

	def test_printed_contents_replaces_the_built_one(self):
		res = self._generate()
		store.replace_sections(
			self.sd.name,
			[
				_sec("Contents", 1, ["Contents"], 1, 1, "1. Intro .... 2"),
				_sec("1. Intro", 1, ["1. Intro"], 2, 5),
			],
		)
		generate_wiki(self.sd.name, wiki_space=res["space"])
		docs = self._by_title(res["root_group"])
		self.assertEqual(docs["Contents"].content, "1. Intro .... 2")
		self.assertEqual(len(docs), 3)

	def test_data_max_length_matches_the_column_width(self):
		self.assertEqual(DATA_MAX_LENGTH, frappe.db.VARCHAR_LEN)

	def test_deep_tree_with_long_titles_stays_within_route_limit(self):
		titles = [f"{i + 1}. " + f"Requirements and responsibilities {i + 1} " * 3 for i in range(9)]
		store.replace_sections(
			self.sd.name, [_sec(title, i + 1, titles[: i + 1], 1, 5) for i, title in enumerate(titles)]
		)
		res = self._generate()

		docs = self._docs_under(res["root_group"])
		self.assertEqual(len(docs), 2 * len(titles) + 1)
		self.assertTrue(all(len(doc.route) <= DATA_MAX_LENGTH for doc in docs.values()))
		self.assertEqual(len({doc.route for doc in docs.values()}), len(docs))

		by_title = self._by_title(res["root_group"])
		for parent_title, child_title in pairwise(titles):
			child = by_title[child_title]
			self.assertEqual(child.parent_wiki_document, by_title[parent_title].name)
			self.assertEqual(child.route.rsplit("/", 1)[0], docs[res["root_group"]].route)

	def test_preview_projects_included_tree(self):
		pv = preview_wiki(self.sd.name)
		self.assertEqual(pv["pages"], 3)
		self.assertEqual(pv["groups"], 1)
		self.assertEqual(pv["excluded"], 0)
		titles = [n["title"] for n in pv["tree"]]
		self.assertEqual(titles, ["1. Intro", "2. Appendix"])
		intro = pv["tree"][0]
		self.assertEqual(len(intro["children"]), 2)

	def _import(self, status):
		self.project = get_or_create_project("Test Project")
		return frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Stop Test Import",
				"project": self.project,
				"pdf": "/private/files/x.pdf",
				"source_document": self.sd.name,
				"status": status,
			}
		).insert(ignore_permissions=True)

	def test_stop_marks_a_stuck_generation_stopped(self):
		imp = self._import("Generating Wiki")
		self.addCleanup(frappe.cache().delete_value, generate_job.stop_key(imp.name))

		imports_api.stop_wiki_generation(imp.name)

		self.assertEqual(frappe.db.get_value("Wikify Import", imp.name, "status"), "Stopped")
		self.assertTrue(frappe.cache().get_value(generate_job.stop_key(imp.name)))

	def test_stop_rejects_an_import_that_is_not_generating(self):
		imp = self._import("Graphed")
		with self.assertRaises(frappe.ValidationError):
			imports_api.stop_wiki_generation(imp.name)

	def test_generate_restarts_a_stopped_import(self):
		imp = self._import("Stopped")
		frappe.cache().set_value(generate_job.stop_key(imp.name), "1")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue") as enqueue,
		):
			imports_api.generate_wiki(imp.name, new_space={"space_name": "x", "route": "x"})

		self.assertEqual(frappe.db.get_value("Wikify Import", imp.name, "status"), "Generating Wiki")
		self.assertFalse(frappe.cache().get_value(generate_job.stop_key(imp.name)))
		self.assertEqual(enqueue.call_args.kwargs["job_id"], generate_job.job_id(imp.name))

	def test_generate_refuses_while_the_stopped_job_is_still_running(self):
		imp = self._import("Stopped")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=True),
			patch.object(frappe, "enqueue") as enqueue,
			self.assertRaises(frappe.ValidationError),
		):
			imports_api.generate_wiki(imp.name, new_space={"space_name": "x", "route": "x"})

		enqueue.assert_not_called()

	def test_generate_refuses_once_already_completed(self):
		imp = self._import("Completed")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue") as enqueue,
			self.assertRaises(frappe.ValidationError),
		):
			imports_api.generate_wiki(imp.name, new_space={"space_name": "x", "route": "x"})

		enqueue.assert_not_called()

	def test_job_ends_early_when_stop_is_requested(self):
		space = self._generate()["space"]
		imp = self._import("Generating Wiki")
		frappe.cache().set_value(generate_job.stop_key(imp.name), "1")

		generate_job.run(imp.name, wiki_space=space)

		imp.reload()
		self.assertEqual(imp.status, "Stopped")
		self.assertFalse(imp.error)
		self.assertFalse(frappe.cache().get_value(generate_job.stop_key(imp.name)))

	def test_successful_run_clears_a_previous_error(self):
		space = self._generate()["space"]
		imp = self._import("Graphed")
		imp.db_set("error", "an earlier failure")

		generate_job.run(imp.name, wiki_space=space)

		imp.reload()
		self.assertEqual(imp.status, "Completed")
		self.assertFalse(imp.error)

	def test_stop_during_the_final_stages_ends_stopped(self):
		imp = self._import("Generating Wiki")

		def finish_while_stop_is_requested(*args, **kwargs):
			frappe.cache().set_value(generate_job.stop_key(imp.name), "1")
			return {"space": None}

		with patch.object(generate_job, "generate_wiki", finish_while_stop_is_requested):
			generate_job.run(imp.name, wiki_space="any")

		imp.reload()
		self.assertEqual(imp.status, "Stopped")
		self.assertFalse(imp.wiki_space)

	def test_stop_keeps_the_persisted_progress(self):
		imp = self._import("Generating Wiki")

		def stop_after_fifty_pages(*args, progress_cb, **kwargs):
			progress_cb(50, 100)
			frappe.cache().set_value(generate_job.stop_key(imp.name), "1")
			progress_cb(51, 100)

		with patch.object(generate_job, "generate_wiki", stop_after_fifty_pages):
			generate_job.run(imp.name, wiki_space="any")

		imp.reload()
		self.assertEqual(imp.status, "Stopped")
		self.assertEqual(imp.stage_progress, 50)

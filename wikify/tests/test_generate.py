# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from itertools import pairwise
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.nestedset import get_descendants_of
from wiki.frappe_wiki.doctype.wiki_document.wiki_document import get_landing_page_for_route

from wikify.api import imports as imports_api
from wikify.engine import generate_wiki, store
from wikify.engine.generate import DATA_MAX_LENGTH, publish_wiki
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


class TestWikiGenerate(IntegrationTestCase):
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
		self.assertNotIn("Gen Test", docs)
		root = frappe.db.get_value("Wiki Space", res["space"], "root_group")
		self.assertEqual(res["root_group"], root)

		intro = docs["1. Intro"]
		self.assertEqual(intro.is_group, 1)
		self.assertEqual(intro.parent_wiki_document, root)

		purpose, scope = docs["1.1 Purpose"], docs["1.2 Scope"]
		self.assertEqual(purpose.is_group, 0)
		self.assertEqual(purpose.parent_wiki_document, intro.name)
		self.assertLess(purpose.sort_order, scope.sort_order)
		scope_section = frappe.db.get_value(
			"Source Section", {"title": "1.2 Scope", "source_document": self.sd.name}, "name"
		)
		self.assertEqual(scope.route, f"{self._space_route}/{slugify('1.2 Scope')}-{scope_section}")
		self.assertEqual(docs["2. Appendix"].parent_wiki_document, root)
		self.assertFalse(any(d.is_published for d in docs.values()))

	def test_a_shared_space_gets_a_folder_per_document(self):
		space = frappe.get_doc(
			{"doctype": "Wiki Space", "space_name": "Shared", "route": self._space_route}
		).insert(ignore_permissions=True)
		self._spaces.add(space.name)

		res = self._generate(wiki_space=space.name)
		generate_wiki(self.sd.name, wiki_space=space.name)

		folder = frappe.get_doc("Wiki Document", res["root_group"])
		self.assertEqual((folder.title, folder.parent_wiki_document), ("Gen Test", space.root_group))
		self.assertEqual(
			frappe.get_all("Wiki Document", filters={"parent_wiki_document": space.root_group}, pluck="name"),
			[folder.name],
		)

	def test_moving_to_a_shared_space_leaves_the_old_space_root_alone(self):
		own = self._generate()
		shared = frappe.get_doc(
			{"doctype": "Wiki Space", "space_name": "Shared", "route": self._space_route + "-shared"}
		).insert(ignore_permissions=True)
		self._spaces.add(shared.name)

		res = self._generate(wiki_space=shared.name)

		self.assertNotEqual(res["root_group"], own["root_group"])
		self.assertIsNone(frappe.db.get_value("Wiki Document", own["root_group"], "parent_wiki_document"))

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
		publish_wiki(res["space"])
		docs = self._by_title(res["root_group"])
		intro, overview = docs["1. Intro"], docs["Overview"]
		self.assertEqual(intro.content, "")
		self.assertEqual(overview.is_group, 0)
		self.assertEqual(overview.parent_wiki_document, intro.name)
		self.assertEqual(overview.content, "overview")
		self.assertLess(overview.sort_order, docs["1.1 Purpose"].sort_order)
		self.assertEqual(get_landing_page_for_route(intro.route)["route"], overview.route)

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
		publish_wiki(res["space"])
		docs = self._by_title(res["root_group"])
		contents = docs["Contents"]
		self.assertEqual(contents.is_group, 0)
		self.assertEqual(contents.parent_wiki_document, res["root_group"])
		self.assertLess(contents.sort_order, docs["1. Intro"].sort_order)
		self.assertIn(f"- [1. Intro](/{docs['1. Intro'].route}) — pp. 1-3", contents.content)
		self.assertNotIn("# Contents", contents.content)
		self.assertIn(f"  - [1.2 Scope](/{docs['1.2 Scope'].route}) — p. 2", contents.content)
		self.assertEqual(get_landing_page_for_route(res["space_route"])["route"], contents.route)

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

	def _import(self, status):
		self.project = get_or_create_project("Test Project")
		imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Draft Test Import",
				"project": self.project,
				"pdf": "/private/files/x.pdf",
				"source_document": self.sd.name,
				"status": status,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "Wikify Import", imp.name)
		self.addCleanup(frappe.db.delete, "Import Log Entry", {"import": imp.name})
		return imp

	def _build_draft(self):
		imp = self._import("Processing")
		with patch.object(frappe, "publish_realtime"):
			generate_job.run(imp.name)
		imp.reload()
		self._spaces.add(imp.wiki_space)
		return imp

	def _published_pages(self, space):
		root = frappe.db.get_value("Wiki Space", space, "root_group")
		names = get_descendants_of("Wiki Document", root, ignore_permissions=True)
		return {frappe.db.get_value("Wiki Document", name, "is_published") for name in names}

	def test_job_builds_an_unpublished_draft_and_lands_in_review(self):
		imp = self._build_draft()

		self.assertEqual(imp.status, "In Review")
		self.assertEqual(frappe.db.get_value("Wiki Space", imp.wiki_space, "is_published"), 0)
		self.assertEqual(self._published_pages(imp.wiki_space), {0})

	def test_render_wiki_page_shows_the_draft_page_and_its_pdf_pages(self):
		from wikify.api.wiki import render_wiki_page

		self._build_draft()
		doc = frappe.db.get_value(
			"Source Section", {"source_document": self.sd.name, "title": "1.2 Scope"}, "wiki_document"
		)

		page = render_wiki_page(doc)

		self.assertEqual(page["title"], "1.2 Scope")
		self.assertIn("In scope.", page["html"])
		self.assertEqual((page["page_start"], page["page_end"]), (2, 2))

	def test_issues_name_the_wiki_page_that_holds_them(self):
		from wikify.engine.review import rules

		self._build_draft()
		sections = store.get_review_sections(self.sd.name)
		scope = next(s for s in sections if s.title == "1.2 Scope")
		detector = rules.Detector(self.sd.name, [], sections, 0.7)

		self.assertEqual(detector._owner(2).wiki_document, scope.wiki_document)

	def test_a_group_with_its_own_text_reviews_its_overview_page(self):
		self._build_draft()
		intro = next(s for s in store.get_review_sections(self.sd.name) if s.title == "1. Intro")

		self.assertEqual(frappe.db.get_value("Wiki Document", intro.wiki_document, "title"), "Overview")
		self.assertEqual(intro.content, "overview")

	def test_an_overview_page_shows_its_groups_pdf_pages(self):
		from wikify.api.wiki import render_wiki_page

		self._build_draft()
		intro = next(s for s in store.get_review_sections(self.sd.name) if s.title == "1. Intro")

		page = render_wiki_page(intro.wiki_document)

		self.assertEqual((page["page_start"], page["page_end"]), (1, 3))

	def test_job_rebuilds_into_the_existing_draft(self):
		imp = self._build_draft()
		space = imp.wiki_space

		with patch.object(frappe, "publish_realtime"):
			generate_job.run(imp.name)

		self.assertEqual(frappe.db.get_value("Wikify Import", imp.name, "wiki_space"), space)

	def test_a_failed_first_build_marks_the_import_failed(self):
		imp = self._import("Processing")

		with (
			patch.object(generate_job, "generate_wiki", side_effect=RuntimeError("boom")),
			patch.object(frappe, "publish_realtime"),
			self.assertRaises(RuntimeError),
		):
			generate_job.run(imp.name)

		self.assertEqual(frappe.db.get_value("Wikify Import", imp.name, "status"), "Failed")

	def test_free_space_route_skips_taken_routes(self):
		route = self._generate()["space_route"]

		self.assertEqual(generate_job.free_space_route(route), f"{route}-2")

	def test_publish_publishes_the_space_and_every_page(self):
		imp = self._build_draft()

		with patch.object(frappe, "publish_realtime"):
			imports_api.publish(imp.name)

		self.assertEqual(frappe.db.get_value("Wikify Import", imp.name, "status"), "Published")
		self.assertEqual(frappe.db.get_value("Wiki Space", imp.wiki_space, "is_published"), 1)
		self.assertEqual(self._published_pages(imp.wiki_space), {1})

	def test_publish_refuses_blocking_spots_the_reviewer_did_not_accept(self):
		imp = self._build_draft()
		page = frappe.db.get_value(
			"Source Section", {"source_document": self.sd.name, "title": "1.2 Scope"}, "wiki_document"
		)
		frappe.db.set_value("Wiki Document", page, "content", "| Organ | Role |\n| Kidney | Filters blood |")

		blocks = imports_api.get_publish_summary(imp.name)["blocks"]
		self.assertEqual(len(blocks), 1)
		for accepted in (None, ["section_lint:another-page"]):
			with self.assertRaises(frappe.ValidationError):
				imports_api.publish(imp.name, accepted_blocks=accepted)
		self.assertEqual(frappe.db.get_value("Wiki Space", imp.wiki_space, "is_published"), 0)

		with patch.object(frappe, "publish_realtime"):
			imports_api.publish(imp.name, accepted_blocks=frappe.as_json(blocks))
		self.assertEqual(frappe.db.get_value("Wiki Space", imp.wiki_space, "is_published"), 1)

	def test_the_publish_summary_says_who_can_read_the_wiki(self):
		imp = self._build_draft()
		space = frappe.get_doc("Wiki Space", imp.wiki_space)

		def readers(*roles):
			space.set("roles", [{"role": role, "permission_level": "Read"} for role in roles])
			space.save(ignore_permissions=True)
			return imports_api.get_publish_summary(imp.name)["readers"]

		self.assertEqual(readers(), {"audience": "logged_in", "roles": []})
		self.assertEqual(readers("Wiki Approver", "All"), {"audience": "logged_in", "roles": []})
		self.assertEqual(readers("Wiki Approver", "Guest"), {"audience": "public", "roles": []})
		self.assertEqual(
			readers("Wiki Approver", "System Manager"),
			{"audience": "roles", "roles": ["Wiki Approver"]},
		)

	def test_publish_refuses_unless_in_review(self):
		imp = self._import("Processing")

		with self.assertRaises(frappe.ValidationError):
			imports_api.publish(imp.name)

# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.share import add as share
from frappe.tests import IntegrationTestCase
from frappe.utils.nestedset import get_descendants_of

from wikify import categories
from wikify.agent.tools import tags as tag_tools
from wikify.agent.tools import wiki as wiki_tools
from wikify.api import categories as categories_api
from wikify.api import review as review_api
from wikify.api import wiki as wiki_api
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.tests import _cleanup
from wikify.tests._projects import make_project, make_user


def _sec(title: str, path: list[str], start: int, end: int, markdown: str) -> Section:
	return Section(
		title=title,
		level=len(path),
		hierarchy_path=path,
		page_start=start,
		page_end=end,
		markdown=markdown,
	)


class TestTagManagementAndBulkEdit(IntegrationTestCase):
	def setUp(self):
		categories.seed_tags_filter()
		self._orig_allow_multiple = frappe.db.get_value(
			"Wikify Filter", categories.TAGS_FILTER, "allow_multiple"
		)
		frappe.db.set_value("Wikify Filter", categories.TAGS_FILTER, "allow_multiple", 1)
		self.addCleanup(
			frappe.db.set_value,
			"Wikify Filter",
			categories.TAGS_FILTER,
			"allow_multiple",
			self._orig_allow_multiple,
		)
		self._created_tags: list[str] = []
		self.addCleanup(self._cleanup_created_tags)
		self._tag_suffix = frappe.generate_hash(length=6)

		self.project = make_project("Bulk & Tags")
		self.addCleanup(_cleanup.delete_project, self.project)
		self.sd = frappe.get_doc(
			{"doctype": "Source Document", "title": "Handbook", "project": self.project, "page_count": 3}
		).insert(ignore_permissions=True)
		self.imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Handbook",
				"project": self.project,
				"pdf": "/files/handbook.pdf",
				"status": "In Review",
				"source_document": self.sd.name,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_document, self.sd.name)

		store.replace_sections(
			self.sd.name,
			[
				_sec("Campus", ["Campus"], 1, 2, ""),
				_sec("Hostel Rules", ["Campus", "Hostel Rules"], 1, 1, "Curfew is 10 PM at ACME."),
				_sec("Library Policy", ["Campus", "Library Policy"], 2, 2, "Borrow 5 books at ACME."),
				_sec("Fees", ["Fees"], 3, 3, "Pay fees at acme office."),
			],
		)
		space = generate_wiki(
			self.sd.name,
			new_space={"space_name": "Bulk Tags", "route": "bulk-" + frappe.generate_hash(length=8)},
		)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, space)
		self.imp.db_set("wiki_space", space)
		frappe.db.set_value("Source Document", self.sd.name, "wiki_space", space)

		rows = frappe.get_all(
			"Source Section",
			filters={"source_document": self.sd.name},
			fields=["name", "title", "wiki_document"],
		)
		self.page = {r.title: r.wiki_document for r in rows}
		self.section = {r.title: r.name for r in rows}

	def _tag_label(self, base: str) -> str:
		return f"{base} {self._tag_suffix}"

	def _make_tag(self, base: str) -> str:
		name, _ = categories.ensure_value(categories.TAGS_FILTER, self._tag_label(base))
		self._created_tags.append(name)
		return name

	def _cleanup_created_tags(self) -> None:
		made = frappe.get_all(
			"Wikify Category",
			filters={"filter": categories.TAGS_FILTER, "label": ["like", f"% {self._tag_suffix}"]},
			pluck="name",
		)
		for name in {*self._created_tags, *made}:
			_cleanup.delete_filter_value(name)

	def test_merge_many_deduplicates_links_and_deletes_sources(self):
		t_hostel = self._make_tag("Hostel")
		t_dorm = self._make_tag("Dorm")
		t_curfew = self._make_tag("Curfew")

		categories.set_values(
			self.section["Hostel Rules"],
			categories.TAGS_FILTER,
			[t_hostel, t_dorm, t_curfew],
			categories.SECTION,
		)
		categories.set_values(
			self.section["Library Policy"], categories.TAGS_FILTER, [t_dorm], categories.SECTION
		)

		res = categories_api.merge_many([t_dorm, t_curfew], t_hostel)
		self.assertEqual(res["target"], t_hostel)
		self.assertEqual(set(res["merged_labels"]), {self._tag_label("Dorm"), self._tag_label("Curfew")})
		self.assertFalse(frappe.db.exists("Wikify Category", t_dorm))
		self.assertFalse(frappe.db.exists("Wikify Category", t_curfew))
		self.assertEqual(
			categories.values_of(self.section["Hostel Rules"], categories.TAGS_FILTER, categories.SECTION),
			[t_hostel],
		)
		self.assertEqual(
			categories.values_of(self.section["Library Policy"], categories.TAGS_FILTER, categories.SECTION),
			[t_hostel],
		)

	def test_bulk_edit_page_tags_add_remove_replace_and_acl(self):
		t_hostel = self._make_tag("Hostel")
		t_policy = self._make_tag("Policy")
		t_fees = self._make_tag("Fees")

		# Group container is skipped; leaf pages are updated.
		res = categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Campus"], self.page["Hostel Rules"], self.page["Library Policy"]],
			add=[t_policy],
		)
		self.assertEqual(res["updated"], 2)
		self.assertEqual(res["skipped"], 1)

		# Add another tag without dropping existing ones.
		categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Hostel Rules"]],
			add=[t_hostel],
		)
		self.assertEqual(
			set(
				categories.values_of(self.section["Hostel Rules"], categories.TAGS_FILTER, categories.SECTION)
			),
			{t_policy, t_hostel},
		)

		# Remove one tag across multiple pages.
		categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Hostel Rules"], self.page["Library Policy"]],
			remove=[t_policy],
		)
		self.assertEqual(
			categories.values_of(self.section["Hostel Rules"], categories.TAGS_FILTER, categories.SECTION),
			[t_hostel],
		)
		self.assertEqual(
			categories.values_of(self.section["Library Policy"], categories.TAGS_FILTER, categories.SECTION),
			[],
		)

		# Replace sets exact list; [] clears all.
		categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Hostel Rules"], self.page["Fees"]],
			replace=[t_fees],
		)
		self.assertEqual(
			categories.values_of(self.section["Hostel Rules"], categories.TAGS_FILTER, categories.SECTION),
			[t_fees],
		)
		categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Hostel Rules"]],
			replace=[],
		)
		self.assertEqual(
			categories.values_of(self.section["Hostel Rules"], categories.TAGS_FILTER, categories.SECTION),
			[],
		)

		# Read-only user is refused.
		reader = make_user("bulk-tag-reader@example.com")
		share("Wikify Project", self.project, reader, read=1)
		share("Wikify Import", self.imp.name, reader, read=1)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(reader)
		with self.assertRaises(frappe.PermissionError):
			categories_api.bulk_edit_page_tags(
				filter=categories.TAGS_FILTER,
				wiki_documents=[self.page["Fees"]],
				add=[t_hostel],
			)

	def test_a_bulk_change_that_fails_leaves_nothing_behind(self):
		pages = [self.page["Hostel Rules"], self.page["Library Policy"]]
		changes = {
			"replace": lambda: wiki_api.bulk_find_replace(pages, find="ACME", replace="Univ"),
			"move": lambda: wiki_api.bulk_move_pages([self.page["Fees"]], self.page["Campus"]),
			"delete": lambda: wiki_api.bulk_delete_pages(pages),
		}
		# The change rolls back its whole transaction, which must not take the fixtures along.
		frappe.db.commit()
		before = self._wiki_state()
		for name, change in changes.items():
			seqs = [0, frappe.ValidationError("no log")] if name == "replace" else frappe.ValidationError
			with (
				self.subTest(name),
				patch("wikify.jobs._util.next_log_seq", side_effect=seqs),
				self.assertRaises(frappe.ValidationError),
			):
				change()
			self.assertEqual(len(frappe.db.after_commit), 0)
			# A caller that catches the error may still commit.
			frappe.db.commit()
			self.assertEqual(self._wiki_state(), before)

	def _wiki_state(self) -> dict:
		return {
			"pages": frappe.get_all(
				"Wiki Document",
				filters={"name": ["in", list(self.page.values())]},
				fields=["name", "content", "parent_wiki_document", "sort_order", "lft", "rgt"],
				order_by="name",
			),
			"sections": frappe.get_all(
				"Source Section",
				filters={"source_document": self.sd.name},
				fields=["name", "wiki_document"],
				order_by="name",
			),
			"decisions": frappe.db.count("Wikify Review Decision", {"source_document": self.sd.name}),
			"logs": frappe.db.count("Import Log Entry", {"import": self.imp.name}),
		}

	def test_a_bulk_change_over_the_limit_is_refused(self):
		too_many = [f"page-{number}" for number in range(wiki_api.MAX_BULK_PAGES + 1)]
		for change in (
			lambda: wiki_api.bulk_find_replace(too_many, find="ACME", replace="Univ"),
			lambda: wiki_api.bulk_move_pages(too_many, self.page["Campus"]),
			lambda: wiki_api.bulk_delete_pages(too_many),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "at most 200 pages at a time, but 201"):
				change()

	def test_many_pages_move_in_one_step(self):
		campus = self.page["Campus"]
		inner = frappe.get_doc(
			{"doctype": "Wiki Document", "title": "Inner", "is_group": 1, "parent_wiki_document": campus}
		).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "cannot move under itself"):
			wiki_api.bulk_move_pages([self.page["Fees"], campus], inner.name)

		space = frappe.db.get_value("Wikify Import", self.imp.name, "wiki_space")
		revisions = frappe.db.count("Wiki Revision", {"wiki_space": space})
		moving = [self.page["Fees"], self.page["Hostel Rules"]]
		wiki_api.bulk_move_pages(moving, inner.name)
		self.assertEqual(frappe.db.count("Wiki Revision", {"wiki_space": space}), revisions + 1)

		in_tree_order = get_descendants_of("Wiki Document", inner.name, order_by="lft asc")
		self.assertEqual(in_tree_order, moving)
		self.assertCountEqual(
			get_descendants_of("Wiki Document", campus), [self.page["Library Policy"], inner.name, *moving]
		)

	def test_bulk_find_replace_preview_apply_and_undo(self):
		targets = [self.page["Hostel Rules"], self.page["Library Policy"], self.page["Fees"]]
		preview = wiki_api.bulk_find_replace(
			targets, find="ACME", replace="Univ", case_sensitive=True, dry_run=True
		)
		self.assertEqual(preview["matched_pages"], 2)
		self.assertEqual(preview["total_matches"], 2)
		self.assertIn("ACME", frappe.db.get_value("Wiki Document", self.page["Hostel Rules"], "content"))

		# Case-insensitive apply updates all 3 pages and records undoable review decisions.
		applied = wiki_api.bulk_find_replace(
			targets, find="ACME", replace="Univ", case_sensitive=False, dry_run=False
		)
		self.assertEqual(applied["matched_pages"], 3)
		self.assertEqual(applied["total_matches"], 3)
		self.assertEqual(
			frappe.db.get_value("Wiki Document", self.page["Fees"], "content"),
			"Pay fees at Univ office.",
		)

		reviewed = review_api.get_review(self.imp.name)["reviewed"]
		self.assertEqual(len(reviewed), 3)
		fees_decision = next(d for d in reviewed if d["wiki_document"] == self.page["Fees"])
		self.assertTrue(fees_decision["can_undo"])
		review_api.undo(self.imp.name, fees_decision["name"])
		self.assertEqual(
			frappe.db.get_value("Wiki Document", self.page["Fees"], "content"),
			"Pay fees at acme office.",
		)

	def test_bulk_move_and_bulk_delete_pages(self):
		moved = wiki_api.bulk_move_pages([self.page["Fees"]], self.page["Campus"])
		self.assertEqual(moved["moved"], 1)
		reviewed = review_api.get_review(self.imp.name)["reviewed"]
		self.assertIn("Moved 1 page (Fees) under 'Campus'", [row["outcome"] for row in reviewed])
		self.assertEqual(
			frappe.db.get_value("Wiki Document", self.page["Fees"], "parent_wiki_document"),
			self.page["Campus"],
		)

		# Refuses deleting a group if its children are not also selected.
		with self.assertRaises(frappe.ValidationError):
			wiki_api.bulk_delete_pages([self.page["Campus"]])

		# Every page plus the top level that holds them must not take the wiki with it.
		space = frappe.db.get_value("Wikify Import", self.imp.name, "wiki_space")
		top = frappe.db.get_value("Wiki Space", space, "root_group")
		with self.assertRaises(frappe.ValidationError):
			wiki_api.bulk_delete_pages([top, *get_descendants_of("Wiki Document", top)])

		# Selecting group + all its children deletes them cleanly deepest-first.
		deleted = wiki_api.bulk_delete_pages(
			[
				self.page["Campus"],
				self.page["Hostel Rules"],
				self.page["Library Policy"],
				self.page["Fees"],
			]
		)
		self.assertEqual(deleted["deleted"], 4)
		[logged] = frappe.get_all(
			"Import Log Entry",
			filters={"import": self.imp.name, "message": ["like", "Deleted 4 pages (%"]},
			pluck="details",
		)
		self.assertCountEqual(
			frappe.parse_json(logged)["titles"], ["Campus", "Hostel Rules", "Library Policy", "Fees"]
		)
		for title in ("Campus", "Hostel Rules", "Library Policy", "Fees"):
			self.assertFalse(frappe.db.exists("Wiki Document", self.page[title]))

	def test_agent_tag_tools_assign_and_list(self):
		hostel_life = self._tag_label("Hostel Life")
		campus_policy = self._tag_label("Campus Policy")

		out_assign = tag_tools._edit_page_tags(
			{
				"wiki_documents": [self.page["Hostel Rules"], self.page["Library Policy"]],
				"add": [hostel_life, campus_policy],
			},
		)
		self.assertIn("Updated tags on 2 of 2 page(s)", out_assign)
		logged = frappe.get_all(
			"Import Log Entry", {"import": self.imp.name, "stage": "assistant"}, pluck="message"
		)
		self.assertEqual(
			logged, [f"Tags on 2 page(s), {categories.TAGS_FILTER}: added '{hostel_life}', '{campus_policy}'"]
		)

		# Tree and page read both surface tags.
		tree_text = wiki_tools._read_wiki_tree({"source_document": self.sd.name})
		self.assertIn(hostel_life, tree_text)
		page_text = wiki_tools._read_wiki_page({"wiki_document": self.page["Hostel Rules"]})
		self.assertIn("Tags: ", page_text)
		self.assertIn(hostel_life, page_text)

		listed = tag_tools._list_tags({"source_document": self.sd.name})
		self.assertRegex(listed, rf"{hostel_life} `\w+` \(2 pages\)")
		self.assertIn(f"- Fees `{self.page['Fees']}`: (untagged)", listed)

		tagged = tag_tools._list_tags({"tag": hostel_life})
		self.assertIn("- Hostel Rules", tagged)
		self.assertNotIn("- Fees", tagged)

		# One text instead of a list is one tag, not one per letter.
		residence = self._tag_label("Residence")
		tag_tools._edit_page_tags({"wiki_documents": self.page["Fees"], "replace": residence})
		self.assertIn(f"Tags: {residence}", wiki_tools._read_wiki_page({"wiki_document": self.page["Fees"]}))

	def test_agent_page_tags_refuse_a_document_filter(self):
		department = categories_api.save_filter(values={"label": self._tag_label("Department")})
		self.addCleanup(_cleanup.delete_filter, department)
		with self.assertRaisesRegex(frappe.ValidationError, "set on documents, not on pages"):
			tag_tools._edit_page_tags(
				{"wiki_documents": [self.page["Fees"]], "filter": department, "replace": []}
			)

	def test_agent_bulk_wiki_tools(self):
		out = wiki_tools._bulk_edit_wiki_pages(
			{
				"wiki_documents": [self.page["Hostel Rules"], self.page["Library Policy"]],
				"find": "ACME",
				"replace": "Institute",
			},
		)
		self.assertIn("Replaced 2 occurrence(s) across 2 page(s)", out)
		self.assertIn("Institute", frappe.db.get_value("Wiki Document", self.page["Hostel Rules"], "content"))
		self.assertIn(
			"Institute", frappe.db.get_value("Wiki Document", self.page["Library Policy"], "content")
		)

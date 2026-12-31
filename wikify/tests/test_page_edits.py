# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""Renaming, moving and editing a draft wiki page by hand."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.agent.tools import wiki as wiki_tools
from wikify.api import activity as activity_api
from wikify.api import page_edits
from wikify.api import review as review_api
from wikify.api import wiki as wiki_api
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.roles import WIKIFY_MANAGER, WIKIFY_USER
from wikify.tests import _cleanup
from wikify.tests._projects import make_project, make_role_user


class TestPageEdits(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.manager = make_role_user("wikify-manager", WIKIFY_MANAGER)
		self.reader = make_role_user("wikify-user", WIKIFY_USER)
		self.project = make_project("Page edits")
		self.addCleanup(_cleanup.delete_project, self.project)
		self.sd = frappe.get_doc(
			{"doctype": "Source Document", "title": "Handbook", "project": self.project, "page_count": 4}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_document, self.sd.name)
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
		for page_no in range(1, 5):
			frappe.get_doc(
				{
					"doctype": "Source Page",
					"source_document": self.sd.name,
					"page_no": page_no,
					"kind": "text",
					"canonical_markdown": f"Sheet {page_no} text.",
				}
			).insert(ignore_permissions=True)
		store.replace_sections(
			self.sd.name,
			[
				Section("Kidney", 1, ["Kidney"], 1, 2, "Kidney text"),
				Section("Filter", 2, ["Kidney", "Filter"], 1, 1, "Filter text"),
				Section("Salts", 2, ["Kidney", "Salts"], 2, 2, "Salts text"),
				Section("Bladder", 1, ["Bladder"], 3, 3, "Bladder text"),
				Section("Nerves", 1, ["Nerves"], 4, 4, "Nerves text"),
			],
		)
		self.space = generate_wiki(
			self.sd.name,
			new_space={"space_name": "Handbook", "route": "edits-" + frappe.generate_hash(length=8)},
		)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, self.space)
		self.imp.db_set("wiki_space", self.space)
		self.root = frappe.db.get_value("Wiki Space", self.space, "root_group")
		sections = frappe.get_all(
			"Source Section",
			filters={"source_document": self.sd.name},
			fields=["name", "title", "wiki_document"],
		)
		self.page = {row.title: row.wiki_document for row in sections}
		self.section = {row.title: row.name for row in sections}
		self.page["Overview"] = self.child_of("Kidney", "Overview")
		self.page["Contents"] = frappe.db.get_value(
			"Wiki Document", {"parent_wiki_document": self.root, "title": "Contents"}
		)
		frappe.set_user(self.manager)

	def child_of(self, group: str, title: str) -> str:
		return frappe.db.get_value(
			"Wiki Document", {"parent_wiki_document": self.page[group], "title": title}
		)

	def value(self, title: str, field: str):
		return frappe.db.get_value("Wiki Document", self.page[title], field)

	def tree(self) -> list:
		def walk(nodes):
			return [
				(node["title"], walk(node["children"])) if node["children"] else node["title"]
				for node in nodes
			]

		return walk(wiki_api.get_wiki_tree(self.space)["children"])

	def done(self) -> list[dict]:
		return review_api.get_review(self.imp.name)["reviewed"]

	def table_spots(self) -> list[dict]:
		return [
			row for row in review_api.get_review(self.imp.name)["issues"] if row["code"] == "section_lint"
		]

	def save(self, title: str, content: str) -> dict:
		opened = page_edits.get_source(self.page[title])
		return page_edits.save(self.page[title], content, opened["fingerprint"])

	def test_a_manager_without_a_wiki_role_moves_and_reorders_pages(self):
		page_edits.move(self.page["Nerves"], self.page["Kidney"], 1)
		page_edits.move(self.page["Kidney"], self.root, 5)
		self.assertEqual(
			self.tree(), ["Contents", "Bladder", ("Kidney", ["Overview", "Nerves", "Filter", "Salts"])]
		)
		page_edits.move(self.page["Filter"], self.root)
		self.assertEqual(
			self.tree(),
			["Contents", "Bladder", ("Kidney", ["Overview", "Nerves", "Salts"]), "Filter"],
		)
		self.assertEqual(
			[row["issue_title"] for row in self.done()],
			[
				"Moved 'Filter' to the top level",
				"Moved 'Kidney' within the top level",
				"Moved 'Nerves' under 'Kidney'",
			],
		)

	def test_a_move_to_the_same_place_leaves_no_trace(self):
		self.assertEqual(page_edits.move(self.page["Salts"], self.page["Kidney"], 2), {"moved": False})
		self.assertEqual(self.done(), [])

	def test_a_page_cannot_go_into_itself_its_pages_or_a_plain_page(self):
		inner = page_edits.move(self.page["Bladder"], self.page["Kidney"])
		self.assertTrue(inner["moved"])
		frappe.db.set_value("Wiki Document", self.page["Bladder"], "is_group", 1)
		before = self.tree()
		for parent, message in (
			("Kidney", "cannot move under itself"),
			("Bladder", "cannot move under itself"),
			("Nerves", "must be a group"),
		):
			with self.assertRaisesRegex(frappe.ValidationError, message):
				page_edits.move(self.page["Kidney"], self.page[parent])
		self.assertEqual(self.tree(), before)

	def test_the_text_of_a_group_stays_in_its_group(self):
		self.assertEqual(wiki_api.get_wiki_tree(self.space)["group_texts"], [self.page["Overview"]])
		page_edits.move(self.page["Overview"], self.page["Kidney"], 2)
		with self.assertRaisesRegex(frappe.ValidationError, "holds the text of the group 'Kidney'"):
			page_edits.move(self.page["Overview"], self.root)
		with self.assertRaisesRegex(frappe.ValidationError, "holds the text of the group 'Kidney'"):
			wiki_tools._move_wiki_page({"wiki_document": self.page["Overview"], "new_parent": self.root})
		page_edits.move(self.page["Kidney"], self.root, 0)
		shown = wiki_api.render_wiki_page(self.page["Overview"])
		self.assertEqual(shown["section"], self.section["Kidney"])

	def test_tags_and_spots_follow_a_moved_and_renamed_page(self):
		frappe.set_user("Administrator")
		tag, _ = categories.ensure_value(categories.TAGS_FILTER, f"Tag {frappe.generate_hash(length=6)}")
		self.addCleanup(_cleanup.delete_filter_value, tag)
		categories.set_values(
			self.section["Nerves"], categories.TAGS_FILTER, [tag], doctype=categories.SECTION
		)
		store.set_wiki_content(self.page["Nerves"], "Nerves text\n\n| | | |")
		frappe.set_user(self.manager)
		page_edits.rename(self.page["Nerves"], "Nervous system")
		page_edits.move(self.page["Nerves"], self.page["Kidney"])
		[spot] = self.table_spots()
		self.assertEqual(spot["target"]["wiki_document"], self.page["Nerves"])
		self.assertEqual([t["name"] for t in wiki_api.get_space_tags(self.space)[self.page["Nerves"]]], [tag])

		self.save("Nerves", "Nerves text")
		self.assertEqual(self.table_spots(), [])

	def test_a_rename_keeps_the_address_and_updates_the_links_that_show_the_title(self):
		route = self.value("Bladder", "route")
		store.set_wiki_content(self.page["Nerves"], f"See [Bladder](/{route}) and [page 3](/{route}).")
		res = page_edits.rename(self.page["Bladder"], "  The [urinary]\nbladder ")
		self.assertEqual(res["title"], "The [urinary] bladder")
		self.assertCountEqual(res["links_updated"], ["Contents", "Nerves"])
		self.assertEqual(self.value("Bladder", "route"), route)
		label = r"[The \[urinary\] bladder]"
		self.assertEqual(self.value("Nerves", "content"), f"See {label}(/{route}) and [page 3](/{route}).")
		self.assertIn(f"- {label}(/{route})", self.value("Contents", "content"))

		page_edits.rename(self.page["Bladder"], "Bladder")
		self.assertIn(f"- [Bladder](/{route})", self.value("Contents", "content"))
		with self.assertRaisesRegex(frappe.ValidationError, "needs a title"):
			page_edits.rename(self.page["Bladder"], " \n ")

	def test_long_titles_leave_room_for_what_changed(self):
		page_edits.rename(self.page["Bladder"], "x" * 300)
		page_edits.move(self.page["Bladder"], self.page["Kidney"])
		self.assertEqual(self.value("Bladder", "title"), "x" * 300)
		short = "x" * 39 + "…"
		self.assertEqual(
			[row["issue_title"] for row in self.done()],
			[
				f"Moved '{short}' under 'Kidney'",
				f"Renamed 'Bladder' to '{short}', also in the links on 1 page (Contents)",
			],
		)

	def test_an_edit_can_be_undone_and_shows_who_made_it(self):
		self.save("Bladder", "New & <b>bold</b> text\n\n- one\n- two")
		self.assertEqual(self.value("Bladder", "content"), "New & <b>bold</b> text\n\n- one\n- two")
		self.assertEqual(
			frappe.db.get_value("Source Section", self.section["Bladder"], "markdown"), "Bladder text"
		)

		frappe.set_user("Administrator")
		page_edits.rename(self.page["Nerves"], "Nervous system")
		runs = activity_api.get_activity(self.imp.name)["runs"]
		self.assertEqual([run["title"] for run in runs], ["Edited the wiki", "Edited the wiki"])
		self.assertEqual(runs[0]["steps"][0]["title"], "Edited 'Bladder'")
		self.assertNotEqual(runs[0]["by"], "You")
		self.assertEqual(runs[1]["by"], "You")

		frappe.set_user(self.manager)
		edit = next(row for row in self.done() if row["issue_title"] == "Edited 'Bladder'")
		self.assertTrue(edit["can_undo"])
		review_api.undo(self.imp.name, edit["name"])
		self.assertEqual(self.value("Bladder", "content"), "Bladder text")

	def test_an_edit_does_not_overwrite_a_newer_version(self):
		opened = page_edits.get_source(self.page["Bladder"])
		wiki_tools._edit_wiki_page(
			{"wiki_document": self.page["Bladder"], "find": "Bladder", "replace": "Urinary"}
		)
		with self.assertRaisesRegex(frappe.TimestampMismatchError, "changed after you opened it"):
			page_edits.save(self.page["Bladder"], "Mine", opened["fingerprint"])
		self.assertEqual(self.value("Bladder", "content"), "Urinary text")

		# A move or a rename leaves the text alone, so it does not get in the way.
		opened = page_edits.get_source(self.page["Bladder"])
		page_edits.move(self.page["Bladder"], self.page["Kidney"])
		page_edits.rename(self.page["Bladder"], "Urinary bladder")
		page_edits.save(self.page["Bladder"], "Mine", opened["fingerprint"])
		self.assertEqual(self.value("Bladder", "content"), "Mine")

	def test_an_edit_without_text_or_change_saves_nothing(self):
		with self.assertRaisesRegex(frappe.ValidationError, "needs some text"):
			self.save("Bladder", " \n")
		with self.assertRaisesRegex(frappe.ValidationError, "group has no text"):
			self.save("Kidney", "Text")
		self.assertEqual(self.save("Bladder", "Bladder text"), {"changed": False})
		self.assertEqual(self.done(), [])

	def assert_all_refused(self, error, message: str):
		before = self.tree() if error is not frappe.DoesNotExistError else None
		for change in (
			lambda: page_edits.move(self.page["Nerves"], self.page["Kidney"]),
			lambda: page_edits.rename(self.page["Nerves"], "Other"),
			lambda: page_edits.save(self.page["Nerves"], "Other", ""),
		):
			with self.assertRaisesRegex(error, message):
				change()
		if before:
			self.assertEqual(self.tree(), before)

	def test_a_reader_changes_nothing(self):
		frappe.set_user(self.reader)
		self.assertTrue(review_api.get_review(self.imp.name)["read_only"])
		self.assert_all_refused(frappe.PermissionError, "")

	def test_a_published_wiki_is_refused(self):
		self.imp.db_set("status", "Published")
		self.assertTrue(review_api.get_review(self.imp.name)["read_only"])
		self.assert_all_refused(frappe.ValidationError, "This wiki is Published")

	def test_the_top_level_is_not_a_page(self):
		with self.assertRaisesRegex(frappe.ValidationError, "top level, not a page"):
			page_edits.rename(self.root, "Other")

	def test_a_page_of_a_hidden_project_reads_like_a_missing_one(self):
		frappe.set_user("Administrator")
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", self.manager)
		self.addCleanup(frappe.set_user, "Administrator")
		add_user_permission("Wikify Project", make_project("Other"), self.manager)
		frappe.set_user(self.manager)
		self.assert_all_refused(frappe.DoesNotExistError, "not found")
		with self.assertRaisesRegex(frappe.DoesNotExistError, "not found"):
			page_edits.get_source(self.page["Nerves"])
		with self.assertRaisesRegex(frappe.DoesNotExistError, "not found"):
			page_edits.get_source("no-such-page")

	def test_a_change_that_fails_halfway_leaves_the_commit_to_the_request(self):
		with (
			patch("wikify.engine.store.add_review_decision", side_effect=RuntimeError),
			patch.object(frappe.db, "commit") as commit,
		):
			for change in (
				lambda: page_edits.move(self.page["Nerves"], self.page["Kidney"]),
				lambda: page_edits.rename(self.page["Nerves"], "Other"),
				lambda: self.save("Nerves", "Other"),
			):
				with self.assertRaises(RuntimeError):
					change()
		commit.assert_not_called()

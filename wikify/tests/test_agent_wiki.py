# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.agent.context import Ctx, resolve_attachments
from wikify.agent.loop import AgentRunner
from wikify.agent.tools import wiki
from wikify.api import review as review_api
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.tests import _cleanup
from wikify.tests._projects import make_project
from wikify.tests.test_agent import FakeLLM, _text_chunk, _tool_chunk


def section(title, path, start, end, markdown):
	return Section(
		title=title, level=len(path), hierarchy_path=path, page_start=start, page_end=end, markdown=markdown
	)


class TestAgentWikiTools(IntegrationTestCase):
	def setUp(self):
		project = make_project("Agent wiki")
		self.addCleanup(_cleanup.delete_project, project)
		self.sd = frappe.get_doc(
			{"doctype": "Source Document", "title": "Agent wiki", "project": project, "page_count": 3}
		).insert(ignore_permissions=True)
		self.imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Agent wiki",
				"project": project,
				"pdf": "/files/a.pdf",
				"status": "In Review",
				"source_document": self.sd.name,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_document, self.sd.name)
		_cleanup.register_session_sweep(self)
		for page_no in (1, 2, 3):
			frappe.get_doc(
				{
					"doctype": "Source Page",
					"source_document": self.sd.name,
					"page_no": page_no,
					"kind": "text",
					"canonical_markdown": f"Sheet {page_no} text.",
					"image": f"/files/sheet-{page_no}.png",
				}
			).insert(ignore_permissions=True)
		store.replace_sections(
			self.sd.name,
			[
				section("Alpha", ["Alpha"], 1, 2, ""),
				section("Alpha One", ["Alpha", "Alpha One"], 1, 1, "First body"),
				section("Alpha Two", ["Alpha", "Alpha Two"], 2, 2, "Second body"),
				section("Beta", ["Beta"], 3, 3, "Third body"),
			],
		)
		space = generate_wiki(
			self.sd.name,
			new_space={"space_name": "Agent wiki", "route": "agent-" + frappe.generate_hash(length=8)},
		)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, space)
		self.imp.db_set("wiki_space", space)
		self.page = {
			s.title: s.wiki_document
			for s in frappe.get_all(
				"Source Section", filters={"source_document": self.sd.name}, fields=["title", "wiki_document"]
			)
		}
		self.ctx = Ctx(session="x", user="Administrator", source_document=self.sd.name)

	def content(self, title):
		return frappe.db.get_value("Wiki Document", self.page[title], "content")

	def test_the_tree_lists_pages_with_ids_and_pdf_pages(self):
		tree = wiki._read_wiki_tree(self.ctx, {})
		self.assertIn(f"- Alpha (group) [p.1-2] `{self.page['Alpha']}`", tree)
		self.assertIn(f"  - Alpha One [p.1] `{self.page['Alpha One']}`", tree)

	def test_reading_a_page_quotes_the_broken_line(self):
		store.set_wiki_content(self.page["Beta"], "|**Tick**|\n\nText\n\n| | | |")
		text = wiki._read_wiki_page(self.ctx, {"wiki_document": self.page["Beta"]})
		self.assertIn("PDF pages: p.3", text)
		self.assertIn("line 5 `| | | |`: orphaned table row", text)

	def test_an_edit_writes_the_wiki_and_can_be_undone(self):
		out = wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "find": "Third", "replace": "Fixed third"}
		)
		self.assertIn("Edited the page", out)
		self.assertEqual(self.content("Beta"), "Fixed third body")
		self.assertEqual(frappe.db.get_value("Source Section", {"title": "Beta"}, "markdown"), "Third body")

		done = review_api.get_review(self.imp.name)["reviewed"][0]
		self.assertTrue(done["can_undo"])
		review_api.undo(self.imp.name, done["name"])
		self.assertEqual(self.content("Beta"), "Third body")

	def test_an_edit_asked_from_a_spot_settles_the_spot(self):
		sheet = frappe.db.get_value("Source Page", {"source_document": self.sd.name, "page_no": 3})
		frappe.db.set_value("Source Page", sheet, "canonical_composite", 0.2)
		spot = f"page_low_score:{sheet}"
		self.assertIn(spot, [i["id"] for i in review_api.get_review(self.imp.name)["issues"]])

		self.ctx.attachments = [{"type": "spot", "name": spot}]
		wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "find": "Third", "replace": "Fixed third"}
		)

		review = review_api.get_review(self.imp.name)
		self.assertNotIn(spot, [i["id"] for i in review["issues"]])
		self.assertEqual(review["reviewed"][0]["issue_id"], spot)
		self.assertTrue(review["reviewed"][0]["can_undo"])

	def test_an_edit_that_misses_changes_nothing(self):
		out = wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "find": "Absent", "replace": "x"}
		)
		self.assertIn("exactly ONE occurrence", out)
		self.assertEqual(self.content("Beta"), "Third body")

	def test_a_published_wiki_is_refused(self):
		self.imp.db_set("status", "Published")
		out = wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "mode": "replace", "content": "x"}
		)
		self.assertIn("Only a draft in review", out)
		self.assertEqual(self.content("Beta"), "Third body")

	def test_add_page_image_appends_the_pdf_page_once(self):
		wiki._add_page_image(self.ctx, {"wiki_document": self.page["Beta"], "page_no": 3})
		again = wiki._add_page_image(self.ctx, {"wiki_document": self.page["Beta"], "page_no": 3})
		self.assertEqual(self.content("Beta"), "Third body\n\n![Page 3](/files/sheet-3.png)\n")
		self.assertIn("already shows", again)

	def test_rewrite_from_pdf_replaces_the_page_with_the_new_reading(self):
		with (
			patch("wikify.engine.reparse.reparse_page", return_value={"markdown": "A clean third sheet."}),
			patch("wikify.engine.store.get_import_pdf_path", return_value="/tmp/a.pdf"),
		):
			out = wiki._rewrite_wiki_page_from_pdf(self.ctx, {"wiki_document": self.page["Beta"]})
		self.assertIn("Rewrote the page", out)
		self.assertEqual(self.content("Beta"), "A clean third sheet.")

	def test_structure_tools_rename_move_create_and_delete(self):
		wiki._rename_wiki_page(self.ctx, {"wiki_document": self.page["Beta"], "title": "Beta Renamed"})
		self.assertEqual(frappe.db.get_value("Wiki Document", self.page["Beta"], "title"), "Beta Renamed")

		wiki._move_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "new_parent": self.page["Alpha"], "index": 0}
		)
		children = frappe.get_all(
			"Wiki Document",
			filters={"parent_wiki_document": self.page["Alpha"]},
			order_by="sort_order asc",
			pluck="name",
		)
		self.assertEqual(children[0], self.page["Beta"])
		self.assertIn(
			"cannot move under itself",
			wiki._move_wiki_page(
				self.ctx, {"wiki_document": self.page["Alpha"], "new_parent": self.page["Alpha"]}
			),
		)

		created = wiki._create_wiki_page(
			self.ctx, {"parent": self.page["Alpha"], "title": "Gamma", "content": "New"}
		)
		gamma = created.rsplit("`", 2)[1]
		self.assertEqual(frappe.db.get_value("Wiki Document", gamma, ["content", "is_published"]), ("New", 0))

		self.assertIn(
			"still holds pages", wiki._delete_wiki_page(self.ctx, {"wiki_document": self.page["Alpha"]})
		)
		wiki._delete_wiki_page(self.ctx, {"wiki_document": gamma})
		self.assertFalse(frappe.db.exists("Wiki Document", gamma))

	def test_a_rename_or_delete_names_the_pages_that_link_there(self):
		route = frappe.db.get_value("Wiki Document", self.page["Beta"], "route")
		store.set_wiki_content(self.page["Alpha One"], f"See [Beta](/{route}).")
		linked = f"'Alpha One' `{self.page['Alpha One']}`"
		address = f"`/{route}` is still linked on"
		page = {"wiki_document": self.page["Beta"]}
		self.assertIn(linked, wiki._rename_wiki_page(self.ctx, {**page, "title": "Beta Two"}))
		deleted = wiki._delete_wiki_page(self.ctx, page)
		self.assertIn(linked, deleted)
		self.assertIn(address, deleted)

	def test_structure_changes_show_in_done_without_undo(self):
		wiki._rename_wiki_page(self.ctx, {"wiki_document": self.page["Beta"], "title": "Beta Two"})
		done = review_api.get_review(self.imp.name)["reviewed"]
		self.assertEqual([d["outcome"] for d in done], ["Renamed 'Beta' to 'Beta Two'"])
		self.assertFalse(done[0]["can_undo"])

	def test_a_page_with_an_earlier_fix_can_still_be_deleted(self):
		wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "find": "Third", "replace": "3rd"}
		)
		wiki._delete_wiki_page(self.ctx, {"wiki_document": self.page["Beta"]})
		self.assertFalse(frappe.db.exists("Wiki Document", self.page["Beta"]))
		outcomes = [d["outcome"] for d in review_api.get_review(self.imp.name)["reviewed"]]
		self.assertIn("Deleted the page 'Beta'", outcomes)

	def test_an_attached_wiki_page_gives_its_text_and_document(self):
		resolved = resolve_attachments([{"type": "wiki_page", "name": self.page["Beta"]}])
		self.assertEqual(resolved.source_document, self.sd.name)
		self.assertIn("Third body", resolved.block)

	def test_an_attached_spot_quotes_its_broken_line(self):
		store.set_wiki_content(self.page["Beta"], "Third body\n\n| | | |")
		section = frappe.db.get_value("Source Section", {"wiki_document": self.page["Beta"]})
		resolved = resolve_attachments(
			[
				{"type": "document", "name": self.sd.name},
				{"type": "spot", "name": f"section_lint:{section}"},
			]
		)
		self.assertIn("## Review spot to fix: A table row is cut off from its table", resolved.block)
		self.assertIn("line 3 `| | | |`: orphaned table row", resolved.block)

	def test_an_edit_reports_the_broken_markup_left(self):
		store.set_wiki_content(self.page["Beta"], "|**Tick**|\n\n| | | |")
		out = wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "find": "|**Tick**|", "replace": "**Tick**"}
		)
		self.assertIn("Broken markup left on the page: line 3 `| | | |`", out)
		out = wiki._edit_wiki_page(
			self.ctx, {"wiki_document": self.page["Beta"], "find": "\n\n| | | |", "replace": ""}
		)
		self.assertIn("No broken markup left.", out)

	def session(self):
		from wikify.agent import session

		sess = session.get_or_create(
			None, user="Administrator", scope="document", source_document=self.sd.name
		)
		session.append_message(sess.name, "user", "Tidy the wiki.", status="done")
		session.set_running(sess.name, True)
		return sess

	def run_agent(self, streams, approved=None):
		events = []
		with (
			patch("wikify.agent.llm.complete_with_tools", FakeLLM(streams)),
			patch(
				"frappe.publish_realtime",
				lambda event, payload=None, *a, **k: events.append((event, payload)),
			),
		):
			AgentRunner(self.session().name, "Administrator", approved_tools=approved).run()
		return events

	def test_delete_waits_for_confirmation(self):
		args = f'{{"wiki_document": "{self.page["Beta"]}"}}'
		events = self.run_agent([[_tool_chunk(0, "c1", "delete_wiki_page", args)], [_text_chunk("Confirm?")]])
		self.assertTrue(any(event.startswith("wikify_agent_confirm") for event, _ in events))
		self.assertTrue(frappe.db.exists("Wiki Document", self.page["Beta"]))

		self.run_agent(
			[[_tool_chunk(0, "c2", "delete_wiki_page", args)], [_text_chunk("Deleted.")]],
			approved=["delete_wiki_page"],
		)
		self.assertFalse(frappe.db.exists("Wiki Document", self.page["Beta"]))

	def test_wiki_edits_batch_into_one_mutation_event(self):
		rename = '{{"wiki_document": "{0}", "title": "{1}"}}'
		events = self.run_agent(
			[
				[
					_tool_chunk(0, "c1", "rename_wiki_page", rename.format(self.page["Beta"], "B")),
					_tool_chunk(1, "c2", "rename_wiki_page", rename.format(self.page["Alpha One"], "A")),
				],
				[_text_chunk("Renamed both.")],
			]
		)
		(mutation,) = [payload for event, payload in events if event == "wikify_agent_mutation"]
		self.assertEqual((mutation["count"], mutation["layers"]), (2, ["wiki"]))

# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""Wikify's tools as Frappe Flow calls them: through its callback, as the owner of the chat."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.flow.daemon.callback import tool_callback
from frappe.flow.lib.agent import sync_agents
from frappe.tests import IntegrationTestCase

from wikify.agent import flow, registry
from wikify.agent.context import describe_view
from wikify.api.assistant import answer_current_view
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.engine.review.queue import ReviewQueue
from wikify.roles import WIKIFY_MANAGER, WIKIFY_USER, ensure_roles
from wikify.tests import _cleanup
from wikify.tests._projects import make_project, make_user


class TestFlowAgent(IntegrationTestCase):
	def setUp(self):
		ensure_roles()
		self.addCleanup(frappe.set_user, "Administrator")
		for doctype in ("Flow Agent", "Flow Model"):
			frappe.db.delete(doctype, {"name": ["like", "%ikify%"]})
		frappe.db.set_value("Flow Model", {"enabled": 1}, "enabled", 0)

	def test_agent_waits_for_the_first_chat_model(self):
		sync_agents()
		self.assertFalse(frappe.db.exists("Flow Agent", flow.AGENT_NAME))

		make_model("Wikify Embedder", embedding=1)
		self.assertFalse(frappe.db.exists("Flow Agent", flow.AGENT_NAME))

		model = make_model()
		self.assertEqual(frappe.db.get_value("Flow Agent", flow.AGENT_NAME, "model"), model)

	def test_every_tool_reaches_the_agent(self):
		make_model()
		expected = registry.build_default_registry().keys() - flow.WITHOUT_FLOW_TOOL | {"current_view"}
		tools = frappe.get_doc("Flow Agent", flow.AGENT_NAME).client_tools()
		self.assertEqual({tool.name for tool in tools}, {f"wikify__{name}" for name in expected})

	def test_a_later_model_leaves_the_sites_choice_alone(self):
		first = make_model()
		make_model("Wikify Second")
		self.assertEqual(frappe.db.get_value("Flow Agent", flow.AGENT_NAME, "model"), first)

	def test_only_tools_that_need_the_user_ask(self):
		asking = {tool.name for tool in flow.TOOLS if tool.needs_user}
		self.assertEqual(
			asking,
			{
				"rewrite_wiki_page_from_pdf",
				"delete_wiki_page",
				"bulk_delete_wiki_pages",
				"merge_tags",
				"delete_tag",
				"save_project_rule",
			},
		)


class FlowTestCase(IntegrationTestCase):
	def setUp(self):
		ensure_roles()
		self.addCleanup(frappe.set_user, "Administrator")
		self.manager = make_role_user("wikify-flow-manager", WIKIFY_MANAGER)
		self.reader = make_role_user("wikify-flow-reader", WIKIFY_USER)
		self.outsider = make_role_user("wikify-flow-outsider")
		if not frappe.db.exists("Flow Agent", flow.AGENT_NAME):
			make_model()

		self.document = self.make_draft_wiki()
		self.page = frappe.db.get_value(
			"Source Section", {"source_document": self.document, "title": "Leave"}, "wiki_document"
		)

	def make_draft_wiki(self) -> str:
		document = (
			frappe.get_doc({"doctype": "Source Document", "title": "Flow Handbook"})
			.insert(ignore_permissions=True)
			.name
		)
		self.addCleanup(_cleanup.delete_document, document)
		store.replace_sections(
			document,
			[
				Section(
					title="Leave",
					level=1,
					hierarchy_path=["Leave"],
					page_start=1,
					page_end=1,
					markdown="Staff get 12 days.",
				)
			],
		)
		frappe.get_doc(
			{
				"doctype": "Source Page",
				"source_document": document,
				"page_no": 1,
				"canonical_markdown": "text of PDF page 1",
			}
		).insert(ignore_permissions=True)
		project = self.project = make_project("Flow Test")
		self.addCleanup(_cleanup.delete_project, project)
		frappe.db.set_value("Source Document", document, "project", project)
		frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Flow Handbook",
				"project": project,
				"pdf": "/files/flow.pdf",
				"status": "In Review",
				"source_document": document,
			}
		).insert(ignore_permissions=True)
		space = generate_wiki(
			document,
			new_space={"space_name": "Flow Test", "route": f"flow-test-{frappe.generate_hash(length=8)}"},
		)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, space)
		frappe.db.set_value("Wikify Import", {"source_document": document}, "wiki_space", space)
		return document

	def new_session(self, user: str) -> str:
		session = frappe.get_doc({"doctype": "Flow Session", "agent": flow.AGENT_NAME, "title": "Test"})
		session.insert(ignore_permissions=True)
		session.db_set("owner", user)
		return session.name


class TestFlowTools(FlowTestCase):
	def call(self, user: str, tool: str, args: dict, mode: str = "execute", token: str | None = None) -> dict:
		session = self.new_session(user)
		# A failed call rolls back its request and Logs commits; both would end this test's transaction.
		with patch.object(frappe.db, "rollback"), patch.object(frappe.db, "commit"):
			return tool_callback(session, f"wikify__{tool}", args, mode, result_token=token)

	def content(self) -> str:
		return frappe.db.get_value("Wiki Document", self.page, "content")

	def test_reader_reads_the_draft(self):
		tree = self.call(self.reader, "read_wiki_tree", {"source_document": self.document})
		self.assertFalse(tree["is_error"], tree)
		self.assertIn(self.page, tree["content"])

	def test_manager_edit_is_applied_and_undoable(self):
		edit = {"wiki_document": self.page, "find": "12 days", "replace": "15 days"}
		result = self.call(self.manager, "edit_wiki_page", edit)
		self.assertFalse(result["is_error"], result)
		self.assertIn("15 days", self.content())
		change = frappe.get_last_doc("Wikify Review Decision", {"source_document": self.document})
		self.assertIn("12 days", change.content_before)
		self.assertIn("15 days", change.content_after)

	def test_reader_cannot_edit(self):
		edit = {"wiki_document": self.page, "find": "12 days", "replace": "15 days"}
		result = self.call(self.reader, "edit_wiki_page", edit)
		self.assertTrue(result["is_error"])
		self.assertIn("Your role cannot make this change", result["content"])
		self.assertIn("12 days", self.content())

	def test_delete_asks_the_user_but_never_the_reader(self):
		page = {"wiki_document": self.page}
		card = self.call(self.manager, "delete_wiki_page", page, mode="confirm")
		self.assertTrue(card["needs_user"])
		self.assertIn("cannot be undone", card["prompt"])

		self.assertEqual(
			self.call(self.reader, "delete_wiki_page", page, mode="confirm"),
			{"requires_confirmation": False},
		)
		self.assertTrue(self.call(self.reader, "delete_wiki_page", page)["is_error"])
		self.assertTrue(frappe.db.exists("Wiki Document", self.page))

	def test_flow_access_alone_gives_no_wikify_access(self):
		result = self.call(self.outsider, "list_tags", {})
		self.assertTrue(result["is_error"])
		self.assertIn("do not have permission to access Wikify", result["content"])

	def test_current_view_asks_the_browser_and_waits(self):
		with patch("frappe.publish_realtime") as publish:
			reply = self.call(self.reader, "current_view", {}, token="t1")
		self.assertEqual(reply, {"pending": True, "timeout": flow.VIEW_TIMEOUT})
		((event, payload), options) = publish.call_args
		self.assertEqual((event, payload["token"], options), (flow.VIEW_EVENT, "t1", {"user": self.reader}))


class TestCurrentView(FlowTestCase):
	def test_every_open_thing_is_described(self):
		frappe.db.set_value("Wikify Project", self.project, "context_prompt", "- Keep dates as printed.")
		view = describe_view(self.project, self.document, 1, self.page)
		self.assertIn("Keep dates as printed.", view)
		self.assertIn(f"## Document: Flow Handbook `{self.document}`\nStatus: In Review.", view)
		self.assertIn("## PDF page 1 of", view)
		self.assertIn("text of PDF page 1", view)
		self.assertIn(f"## Wiki page `{self.page}`", view)
		self.assertIn("Staff get 12 days.", view)
		self.assertNotIn("not change it", view)

	def test_the_selected_spot_is_described(self):
		frappe.db.set_value("Wiki Document", self.page, "content", "Staff get <b>12 days.")
		spot = ReviewQueue(self.document).open[0]
		view = describe_view(self.project, self.document, 1, self.page, spot["id"])
		self.assertIn(f"## Review spot to fix: {spot['title']}", view)

	def test_project_comes_from_the_document(self):
		self.assertIn("## Project: Flow Test", describe_view(document=self.document))

	def test_reader_is_told_apart(self):
		frappe.set_user(self.reader)
		self.assertIn("can read this but not change it", describe_view(document=self.document))

	def test_nothing_open(self):
		self.assertIn("no project or document open", describe_view())

	def test_gone_and_private_things_are_left_out(self):
		self.assertIn("no project or document open", describe_view("gone", "gone", 3, "gone", "gone"))
		frappe.set_user(self.outsider)
		view = describe_view(self.project, self.document, 1, self.page)
		self.assertNotIn("Staff get", view)
		self.assertNotIn("Flow Handbook", view)

	def test_answer_goes_to_the_waiting_call(self):
		session = self.new_session(self.reader)
		frappe.set_user(self.reader)
		with patch("wikify.api.assistant.screen_result", return_value={"delivered": True}) as answer:
			answer_current_view(session, "t1", document=self.document, pdf_page=1)
		self.assertEqual(answer.call_args.args, (session, "t1"))
		self.assertIn("text of PDF page 1", answer.call_args.kwargs["screen"])

	def test_outsider_cannot_answer(self):
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			answer_current_view("any", "t1", document=self.document)


def make_model(title: str = "Wikify Test Model", embedding: int = 0) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": title,
				"model_id": "openai/gpt-4o-mini",
				"enabled": 1,
				"embedding": embedding,
			}
		)
		.insert()
		.name
	)


def make_role_user(prefix: str, *roles: str) -> str:
	user = frappe.get_doc("User", make_user(f"{prefix}@example.com"))
	user.set("roles", [])
	user.save(ignore_permissions=True)
	user.add_roles("Flow User", *roles)
	return user.name

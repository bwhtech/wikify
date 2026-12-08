# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
from frappe.flow import ToolContext
from frappe.flow.lib.agent import _tool_import_path
from frappe.tests.utils import FrappeTestCase

from wikify.agent import flow
from wikify.tests import test_agent_wiki


class TestFlowAgent(FrappeTestCase):
	setUp = test_agent_wiki.TestAgentWikiTools.setUp
	content = test_agent_wiki.TestAgentWikiTools.content

	def call(self, tool, **args):
		"""The tool's result and the mutation events it published."""
		ctx = ToolContext(session_id="flow-test", agent="wikify/Wikify", user=frappe.session.user)
		with patch("wikify.agent.flow.frappe.publish_realtime") as publish:
			result = tool(**args, ctx=ctx)
		return result, [call for call in publish.call_args_list if call.args[0] == "wikify_agent_mutation"]

	def test_the_agent_has_the_wikify_tools_and_reads_the_screen(self):
		with patch("wikify.agent.flow.frappe.db.get_value", return_value="Some Model"):
			[agent] = flow.agents()
		self.assertEqual((agent.name, agent.model), ("wikify/Wikify", "Some Model"))
		names = {tool.name for tool in agent.tools}
		self.assertLessEqual({"read_screen", "read_project", "edit_wiki_page", "reclassify"}, names)

	def test_flow_can_import_each_tool_back(self):
		for tool in flow.TOOLS:
			self.assertEqual(_tool_import_path(tool), f"wikify.agent.flow.{tool.name}")

	def test_destructive_tools_wait_for_approval(self):
		self.assertTrue(flow.delete_wiki_page.requires_confirmation)
		self.assertTrue(flow.merge_section_types.requires_confirmation)
		self.assertFalse(flow.edit_wiki_page.requires_confirmation)
		self.assertTrue(flow.rewrite_wiki_page_from_pdf.background)

	def test_an_edit_changes_the_page_and_reloads_its_document(self):
		result, events = self.call(
			flow.edit_wiki_page, wiki_document=self.page["Alpha One"], find="First body", replace="First text"
		)
		self.assertIn("First text", self.content("Alpha One"))
		self.assertNotIn("Nothing", result)
		self.assertEqual(len(events), 1)
		self.assertEqual(events[0].args[1], {"source_documents": [self.sd.name], "layers": ["wiki"]})
		self.assertEqual(events[0].kwargs, {"user": frappe.session.user, "after_commit": True})

	def test_a_deleted_page_still_names_its_document(self):
		_, events = self.call(flow.delete_wiki_page, wiki_document=self.page["Beta"])
		self.assertFalse(frappe.db.exists("Wiki Document", self.page["Beta"]))
		self.assertEqual(events[0].args[1]["source_documents"], [self.sd.name])

	def test_a_read_publishes_nothing(self):
		result, events = self.call(flow.read_wiki_tree, source_document=self.imp.name)
		self.assertIn("Alpha One", result)
		self.assertEqual(events, [])

	def test_a_user_without_wikify_is_refused(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		result, _ = self.call(flow.read_wiki_tree, source_document=self.sd.name)
		self.assertEqual(result, "You don't have access to Wikify.")

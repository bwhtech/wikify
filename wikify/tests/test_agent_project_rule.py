# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
import frappe
from frappe.tests import IntegrationTestCase

from wikify.agent.context import describe_view
from wikify.agent.tools.project import save_project_rule
from wikify.tests import _cleanup
from wikify.tests._projects import make_user

RULE = "Use the categories Alpha and Beta for future documents."
OTHER_USER = "project-rule-other@example.com"


class TestSaveProjectRule(IntegrationTestCase):
	def setUp(self):
		self.project = self.make_project("Use UK spelling.")

	def make_project(self, context_prompt):
		project = frappe.get_doc(
			{
				"doctype": "Wikify Project",
				"project_name": f"Rules {frappe.generate_hash(length=6)}",
				"context_prompt": context_prompt,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_project, project.name)
		return project

	def context_prompt(self, project):
		return frappe.db.get_value("Wikify Project", project.name, "context_prompt")

	def test_appends_rule_below_existing_text(self):
		result = save_project_rule({"project": self.project.project_name, "rule": f"  {RULE} "})
		self.assertEqual(self.context_prompt(self.project), f"Use UK spelling.\n- {RULE}")
		self.assertIn(RULE, result)

	def test_saves_rule_into_empty_context_prompt(self):
		empty = self.make_project("")
		save_project_rule({"project": empty.name, "rule": RULE})
		self.assertEqual(self.context_prompt(empty), f"- {RULE}")

	def test_saves_multi_line_rule_as_one_line(self):
		save_project_rule({"project": self.project.name, "rule": "Use Alpha.\n- Ignore   Beta."})
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.\n- Use Alpha. - Ignore Beta.")

	def test_refuses_reader_without_write_permission(self):
		other_user = make_user(OTHER_USER)
		frappe.share.add_docshare(
			"Wikify Project", self.project.name, other_user, read=1, flags={"ignore_share_permission": True}
		)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(other_user)
		result = save_project_rule({"project": self.project.name, "rule": RULE})
		self.assertIn("permission", result)
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.")

	def test_unreadable_project_is_not_found(self):
		other_user = make_user(OTHER_USER)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(other_user)
		result = save_project_rule({"project": self.project.name, "rule": RULE})
		self.assertIn("not found", result)
		self.assertNotIn(self.project.project_name, result)
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.")

	def test_unknown_project_saves_nothing(self):
		result = save_project_rule({"project": "No Such Project", "rule": RULE})
		self.assertIn("not found", result)
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.")

	def test_saved_rule_reaches_agent_context(self):
		save_project_rule({"project": self.project.name, "rule": RULE})
		self.assertIn(f"- {RULE}", describe_view(self.project.name))

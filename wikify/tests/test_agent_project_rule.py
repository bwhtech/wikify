# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.tests.utils import FrappeTestCase

from wikify.agent.context import Ctx
from wikify.agent.tools.project import read_project, save_project_rule
from wikify.tests import _cleanup
from wikify.tests.test_ask_history import make_user

RULE = "Use the categories Alpha and Beta for future documents."
OTHER_USER = "project-rule-other@example.com"


class TestSaveProjectRule(FrappeTestCase):
	def setUp(self):
		self.project = self.make_project("Use UK spelling.")
		self.ctx = Ctx(project=self.project.name)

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
		result = save_project_rule(self.ctx, {"project": self.project.project_name, "rule": f"  {RULE} "})
		self.assertEqual(self.context_prompt(self.project), f"Use UK spelling.\n- {RULE}")
		self.assertIn(RULE, result)

	def test_saves_rule_into_empty_context_prompt(self):
		empty = self.make_project("")
		save_project_rule(self.ctx, {"project": empty.name, "rule": RULE})
		self.assertEqual(self.context_prompt(empty), f"- {RULE}")

	def test_saves_multi_line_rule_as_one_line(self):
		save_project_rule(self.ctx, {"project": self.project.name, "rule": "Use Alpha.\n- Ignore   Beta."})
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.\n- Use Alpha. - Ignore Beta.")

	def test_refuses_reader_without_write_permission(self):
		other_user = make_user(OTHER_USER)
		frappe.share.add_docshare(
			"Wikify Project", self.project.name, other_user, read=1, flags={"ignore_share_permission": True}
		)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(other_user)
		result = save_project_rule(self.ctx, {"project": self.project.name, "rule": RULE})
		self.assertIn("permission", result)
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.")

	def test_unreadable_project_is_not_found(self):
		other_user = make_user(OTHER_USER)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(other_user)
		result = save_project_rule(self.ctx, {"project": self.project.name, "rule": RULE})
		self.assertIn("not found", result)
		self.assertNotIn(self.project.project_name, result)
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.")

	def test_unknown_project_saves_nothing(self):
		result = save_project_rule(self.ctx, {"project": "No Such Project", "rule": RULE})
		self.assertIn("not found", result)
		self.assertEqual(self.context_prompt(self.project), "Use UK spelling.")

	def test_read_project_gives_its_context_prompt_and_documents(self):
		handbook = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Rules handbook",
				"project": self.project.name,
				"pdf": "/files/rules.pdf",
				"status": "In Review",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_import, handbook.name)
		result = read_project(self.ctx, {"project": self.project.project_name})
		self.assertIn("Use UK spelling.", result)
		self.assertIn("Rules handbook (In Review)", result)

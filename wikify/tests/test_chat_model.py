# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.tests.utils import FrappeTestCase

from wikify.agent import llm
from wikify.api.projects import get_agent_models


class TestChatModel(FrappeTestCase):
	def _settings_agent_model(self, value):
		doc = frappe.get_doc("Wikify Settings")
		doc.agent_model = value
		doc.save(ignore_permissions=True)

	def test_resolve_model_prefers_explicit(self):
		self.assertEqual(llm.resolve_model("foo/bar"), "foo/bar")

	def test_resolve_model_project_overrides_settings(self):
		self._settings_agent_model("settings/model")
		proj = frappe.get_doc(
			{
				"doctype": "Wikify Project",
				"project_name": f"P {frappe.generate_hash(length=6)}",
				"agent_model": "project/model",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(llm.resolve_model(project=proj.name), "project/model")

	def test_resolve_model_falls_back_to_settings_then_builtin(self):
		self._settings_agent_model("settings/model")
		self.assertEqual(llm.resolve_model(), "settings/model")
		self._settings_agent_model("")
		self.assertEqual(llm.resolve_model(), llm.DEFAULT_AGENT_MODEL)

	def test_agent_models_lists_default_first(self):
		self._settings_agent_model("")
		models = llm.agent_models()
		self.assertEqual(models[0], llm.DEFAULT_AGENT_MODEL)
		self.assertEqual(len(models), len(set(models)))
		self.assertEqual(get_agent_models(), models)

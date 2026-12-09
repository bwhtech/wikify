# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

"""Slice 10 — project hierarchy: the Wikify Project DocType guards, the denormalized
import_count + project_name.
"""

import frappe
from frappe.tests import IntegrationTestCase

from wikify.api import projects as projects_api


class TestProjects(IntegrationTestCase):
	def test_cannot_delete_non_empty_project(self):
		name = projects_api.create_project("Has Imports")
		imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Doc",
				"pdf": "/files/x.pdf",
				"project": name,
				"status": "In Review",
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Wikify Project", name)
		# Empty it, then deletion succeeds.
		imp.delete()
		frappe.delete_doc("Wikify Project", name)
		self.assertFalse(frappe.db.exists("Wikify Project", name))

	def test_import_count_denormalized(self):
		"""import_count tracks Import insert/delete; project_name is fetched onto the Import."""
		name = projects_api.create_project("Counted")
		self.assertEqual(frappe.db.get_value("Wikify Project", name, "import_count"), 0)
		imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Doc",
				"pdf": "/files/x.pdf",
				"project": name,
				"status": "In Review",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Wikify Project", name, "import_count"), 1)
		self.assertEqual(imp.project_name, "Counted")
		imp.delete()
		self.assertEqual(frappe.db.get_value("Wikify Project", name, "import_count"), 0)

	def test_create_project_requires_name(self):
		with self.assertRaises(frappe.ValidationError):
			projects_api.create_project("   ")

	def test_list_projects_sorts_by_name(self):
		projects_api.create_project("Zeta")
		projects_api.create_project("Alpha")
		names = [row["project_name"] for row in projects_api.list_projects()]
		self.assertEqual(names, sorted(names, key=str.casefold))

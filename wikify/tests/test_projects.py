# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

"""Slice 10 — project hierarchy: the Wikify Project DocType guards, the denormalized
import_count + project_name.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.api import projects as projects_api
from wikify.patches.v1_12 import slugify_project_names
from wikify.wikify.doctype.wikify_project import wikify_project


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

	def test_a_project_is_named_by_its_slug(self):
		self.assertEqual(projects_api.create_project("Slug Test & Policies"), "slug-test-policies")

	def test_a_taken_slug_gets_a_random_suffix(self):
		projects_api.create_project("Slug Taken & Policies")
		name = projects_api.create_project("Slug Taken: Policies")
		self.assertRegex(name, r"^slug-taken-policies-[0-9a-f]{4}$")

	def test_a_new_project_name_keeps_the_slug(self):
		name = projects_api.create_project("Slug Before")
		self.assertEqual(projects_api.update_project(name, project_name="Slug After"), "slug-before")

	def test_slug_is_safe_in_a_url(self):
		for project_name, slug in {
			"  Children's / Notes\\2026?#%  ": "childrens-notes-2026",
			"छात्र पुस्तिका": "छात्र-पुस्तिका",
			"!!!": "",
			"a" * 59 + " bcd": "a" * 59,
		}.items():
			with self.subTest(project_name):
				self.assertEqual(wikify_project.project_slug(project_name), slug)

	def test_a_name_without_letters_gets_a_fallback(self):
		self.assertRegex(projects_api.create_project("!!!"), r"^project(-[0-9a-f]{4})?$")

	def test_patch_renames_old_projects_with_their_links(self):
		old = "PRJ-2020-99999"
		project = frappe.new_doc("Wikify Project", project_name="Slug Patch Test")
		project.insert(set_name=old)
		document = frappe.get_doc(
			{"doctype": "Source Document", "title": "Slug Patch Doc", "project": old}
		).insert()

		with patch.object(wikify_project, "queue_project_rebuild") as rebuild:
			slugify_project_names.execute()
			slugify_project_names.execute()

		self.assertFalse(frappe.db.exists("Wikify Project", old))
		self.assertEqual(document.reload().project, "slug-patch-test")
		rebuilt = [call.args[0] for call in rebuild.call_args_list]
		self.assertEqual(rebuilt.count(old), 1)
		self.assertEqual(rebuilt.count("slug-patch-test"), 1)

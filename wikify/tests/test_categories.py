# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.share import add as share
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.api import categories as categories_api
from wikify.categories import effective_values, set_values, values_of
from wikify.tests._projects import make_project, make_user


def make_filter(label: str, **values) -> str:
	return (
		frappe.get_doc(
			{"doctype": "Wikify Filter", "label": f"{label} {frappe.generate_hash(length=6)}", **values}
		)
		.insert()
		.name
	)


def make_value(filter_name: str, label: str, **values) -> str:
	return (
		frappe.get_doc({"doctype": "Wikify Category", "filter": filter_name, "label": label, **values})
		.insert()
		.name
	)


def make_import(project: str) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Handbook",
				"pdf": "/files/handbook.pdf",
				"project": project,
				"status": "In Review",
			}
		)
		.insert()
		.name
	)


class CategoriesTestCase(IntegrationTestCase):
	def setUp(self):
		self.department = make_filter("Department")
		self.campus = make_filter("Campus", allow_multiple=1)
		self.finance = make_value(self.department, "Finance")
		self.academic = make_value(self.department, "Academic Affairs")
		self.north = make_value(self.campus, "North Campus")
		self.south = make_value(self.campus, "South Campus")
		self.project = make_project()
		self.imp = make_import(self.project)

	def effective(self, filter_name):
		return [row["category"] for row in effective_values([self.imp])[self.imp].get(filter_name, [])]


class TestCategories(CategoriesTestCase):
	def test_import_inherits_project_values(self):
		set_values("Wikify Project", self.project, self.department, [self.finance])

		self.assertEqual(self.effective(self.department), [self.finance])
		self.assertTrue(effective_values([self.imp])[self.imp][self.department][0]["inherited"])
		self.assertEqual(self.effective(self.campus), [])

	def test_import_values_replace_project_values_for_that_filter_only(self):
		set_values("Wikify Project", self.project, self.department, [self.finance])
		set_values("Wikify Project", self.project, self.campus, [self.north])

		set_values("Wikify Import", self.imp, self.department, [self.academic])

		self.assertEqual(self.effective(self.department), [self.academic])
		self.assertEqual(self.effective(self.campus), [self.north])

	def test_setting_the_project_values_again_drops_the_import_rows(self):
		set_values("Wikify Project", self.project, self.department, [self.finance])
		set_values("Wikify Import", self.imp, self.department, [self.academic])

		set_values("Wikify Import", self.imp, self.department, [self.finance])

		self.assertEqual(values_of("Wikify Import", self.imp, self.department), [])
		set_values("Wikify Project", self.project, self.department, [self.academic])
		self.assertEqual(self.effective(self.department), [self.academic])

	def test_setting_one_filter_keeps_the_other_filters_rows(self):
		set_values("Wikify Import", self.imp, self.campus, [self.north, self.south])
		set_values("Wikify Import", self.imp, self.department, [self.finance])

		self.assertEqual(values_of("Wikify Import", self.imp, self.campus), [self.north, self.south])

	def test_single_value_filter_refuses_two_values(self):
		with self.assertRaises(frappe.ValidationError):
			set_values("Wikify Import", self.imp, self.department, [self.finance, self.academic])

	def test_value_of_another_filter_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			set_values("Wikify Import", self.imp, self.department, [self.north])

	def test_value_labels_are_unique_per_filter_ignoring_case_and_spaces(self):
		with self.assertRaises(frappe.DuplicateEntryError):
			make_value(self.campus, " north  campus ")
		make_value(self.department, "North Campus")

	def test_filter_with_values_cannot_be_deleted(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Wikify Filter", self.department)

	def test_deleting_an_import_keeps_the_value_it_created(self):
		value = make_value(self.campus, "East Campus", added_by="Wikify", created_from=self.imp)

		frappe.delete_doc("Wikify Import", self.imp)

		self.assertIsNone(frappe.db.get_value("Wikify Category", value, "created_from"))


class TestImportValuesApi(CategoriesTestCase):
	def sources(self):
		return {
			name: (found["source"], found["values"])
			for name, found in categories_api.get_import_values(self.imp)["filters"].items()
		}

	def test_says_where_each_filter_got_its_values(self):
		set_values("Wikify Project", self.project, self.department, [self.finance])
		set_values("Wikify Import", self.imp, self.campus, [self.north])

		self.assertEqual(
			self.sources(),
			{self.department: ("project", [self.finance]), self.campus: ("user", [self.north])},
		)

	def test_wikify_picks_carry_their_page_and_quote(self):
		categories.replace_rows(
			"Wikify Import",
			self.imp,
			self.campus,
			[{"category": self.north, "added_by": "Wikify", "page_no": 3, "evidence": "North hostel"}],
		)

		found = categories_api.get_import_values(self.imp)["filters"][self.campus]
		self.assertEqual(found["source"], "wikify")
		self.assertEqual(
			found["picks"], [{"label": "North Campus", "page_no": 3, "evidence": "North hostel"}]
		)

	def test_setting_import_values_logs_the_change(self):
		with patch("wikify.api.categories.log") as log:
			categories_api.set_values("Wikify Import", self.imp, self.campus, [self.north, self.south])

		self.assertEqual(log.call_args.kwargs["event"], "categories.set")
		self.assertEqual(
			log.call_args.kwargs["meta"],
			{"filter": self.campus, "values": ["North Campus", "South Campus"]},
		)

	def test_a_reader_sees_the_values_but_cannot_change_them(self):
		user = make_user("categories-reader@example.com")
		share("Wikify Project", self.project, user, read=1)
		share("Wikify Import", self.imp, user, read=1)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

		self.assertFalse(categories_api.get_import_values(self.imp)["can_write"])
		with self.assertRaises(frappe.PermissionError):
			categories_api.set_values("Wikify Import", self.imp, self.campus, [self.north])

	def test_only_projects_and_imports_take_values(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.set_values("User", "Administrator", self.campus, [self.north])


class TestSeedFilters(IntegrationTestCase):
	def test_seeds_four_filters_only_when_empty(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		categories.seed_filters()

		filters = frappe.get_all(
			"Wikify Filter",
			fields=["label", "ai_can_add", "allow_multiple", "show_in_numbers", "empty_label"],
			order_by="sort_order asc",
		)
		self.assertEqual(
			[row.label for row in filters], ["Department", "Campus", "Category", "Document type"]
		)
		self.assertEqual([row.ai_can_add for row in filters], [0, 0, 1, 1])
		self.assertEqual(filters[1].empty_label, "All campuses")

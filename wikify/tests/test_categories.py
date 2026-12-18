# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.share import add as share
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.api import categories as categories_api
from wikify.categories import import_values, set_values, values_of
from wikify.patches.v1_6 import empty_campus_means_all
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


class TestCategories(CategoriesTestCase):
	def test_import_values_are_grouped_by_filter(self):
		set_values(self.imp, self.department, [self.finance])
		set_values(self.imp, self.campus, [self.north, self.south])

		self.assertEqual(
			import_values([self.imp]),
			{self.imp: {self.department: [self.finance], self.campus: [self.north, self.south]}},
		)

	def test_documents_in_one_project_keep_their_own_values(self):
		other = make_import(self.project)
		set_values(self.imp, self.department, [self.finance])

		self.assertEqual(values_of(other, self.department), [])

	def test_setting_one_filter_keeps_the_other_filters_rows(self):
		set_values(self.imp, self.campus, [self.north, self.south])
		set_values(self.imp, self.department, [self.finance])
		set_values(self.imp, self.department, [self.academic])

		self.assertEqual(values_of(self.imp, self.campus), [self.north, self.south])
		self.assertEqual(values_of(self.imp, self.department), [self.academic])

	def test_single_value_filter_refuses_two_values(self):
		with self.assertRaises(frappe.ValidationError):
			set_values(self.imp, self.department, [self.finance, self.academic])

	def test_value_of_another_filter_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			set_values(self.imp, self.department, [self.north])

	def test_value_labels_are_unique_per_filter_ignoring_case_and_spaces(self):
		with self.assertRaises(frappe.DuplicateEntryError):
			make_value(self.campus, " north  campus ")
		make_value(self.department, "North Campus")

	def test_filter_with_values_cannot_be_deleted(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Wikify Filter", self.department)

	def test_a_reader_sees_the_values_but_cannot_change_them(self):
		set_values(self.imp, self.campus, [self.north])
		user = make_user("categories-reader@example.com")
		share("Wikify Project", self.project, user, read=1)
		share("Wikify Import", self.imp, user, read=1)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

		found = categories_api.get_import_values(self.imp)
		self.assertEqual(found, {"can_write": False, "values": {self.campus: [self.north]}})
		with self.assertRaises(frappe.PermissionError):
			categories_api.set_values(self.imp, self.campus, [self.south])


class TestValueAdmin(CategoriesTestCase):
	def test_merge_moves_links_once_and_deletes_the_value(self):
		other = make_import(self.project)
		finance_dup = make_value(self.department, "Finance Office")
		set_values(self.imp, self.campus, [self.north, self.south])
		set_values(other, self.campus, [self.south])

		categories_api.merge(self.south, self.north)

		self.assertEqual(values_of(self.imp, self.campus), [self.north])
		self.assertEqual(values_of(other, self.campus), [self.north])
		self.assertFalse(frappe.db.exists("Wikify Category", self.south))
		with self.assertRaises(frappe.ValidationError):
			categories_api.merge(finance_dup, self.north)

	def test_remove_takes_the_value_off_documents_and_keeps_them(self):
		set_values(self.imp, self.campus, [self.north, self.south])

		categories_api.remove(self.north)

		self.assertEqual(values_of(self.imp, self.campus), [self.south])
		self.assertFalse(frappe.db.exists("Wikify Category", self.north))
		self.assertTrue(frappe.db.exists("Wikify Import", self.imp))

	def test_counts_the_documents_with_each_value(self):
		second = make_import(self.project)
		third = make_import(make_project())
		set_values(self.imp, self.department, [self.finance])
		set_values(second, self.department, [self.finance])
		set_values(third, self.department, [self.academic])

		counts = categories_api.document_counts()

		self.assertEqual(counts[self.finance], 2)
		self.assertEqual(counts[self.academic], 1)

	def test_rename(self):
		value = make_value(self.department, "Fnance Office")

		categories_api.rename(value, "Finance Office")

		self.assertEqual(frappe.db.get_value("Wikify Category", value, "label"), "Finance Office")
		with self.assertRaises(frappe.DuplicateEntryError):
			categories_api.rename(value, "finance")

	def test_only_a_system_manager_changes_values(self):
		frappe.set_user(make_user("categories-reader@example.com"))
		try:
			with self.assertRaises(frappe.PermissionError):
				categories_api.remove(self.north)
			with self.assertRaises(frappe.PermissionError):
				categories_api.get_filters(with_counts=True)
			self.assertTrue(categories_api.get_filters())
		finally:
			frappe.set_user("Administrator")


class TestFilterAdmin(CategoriesTestCase):
	def test_new_filter_goes_last(self):
		name = categories_api.save_filter(values={"label": f"Audience {frappe.generate_hash(length=6)}"})

		last = max(frappe.get_all("Wikify Filter", pluck="sort_order"))
		self.assertEqual(frappe.db.get_value("Wikify Filter", name, "sort_order"), last)

	def test_new_label_renames_the_filter_and_its_links(self):
		set_values(self.imp, self.campus, [self.north])
		label = f"Site {frappe.generate_hash(length=6)}"

		name = categories_api.save_filter(
			self.campus, {"label": label, "show_in_list": 1, "empty_means_all": 1}
		)

		self.assertEqual(name, label)
		self.assertEqual(
			frappe.db.get_value("Wikify Filter", name, ["show_in_list", "empty_means_all"]), (1, 1)
		)
		self.assertEqual(frappe.db.get_value("Wikify Category", self.north, "filter"), name)
		self.assertEqual(values_of(self.imp, name), [self.north])

	def test_one_value_only_when_no_document_holds_two(self):
		set_values(self.imp, self.campus, [self.north, self.south])

		with self.assertRaises(frappe.ValidationError):
			categories_api.save_filter(self.campus, {"allow_multiple": 0})

		set_values(self.imp, self.campus, [self.north])
		categories_api.save_filter(self.campus, {"allow_multiple": 0})
		self.assertEqual(frappe.db.get_value("Wikify Filter", self.campus, "allow_multiple"), 0)

	def test_delete_only_an_empty_filter(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.delete_filter(self.department)

		empty = make_filter("Audience")
		categories_api.delete_filter(empty)
		self.assertFalse(frappe.db.exists("Wikify Filter", empty))


class TestSeedFilters(IntegrationTestCase):
	def test_seeds_four_filters_only_when_empty(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		categories.seed_filters()

		filters = frappe.get_all(
			"Wikify Filter",
			fields=["label", "allow_multiple", "show_in_numbers", "empty_label", "empty_means_all"],
			order_by="sort_order asc",
		)
		self.assertEqual(
			[row.label for row in filters], ["Department", "Campus", "Category", "Document type"]
		)
		self.assertEqual([row.allow_multiple for row in filters], [0, 1, 1, 0])
		self.assertEqual(filters[1].empty_label, "All campuses")
		self.assertEqual([row.empty_means_all for row in filters], [0, 1, 0, 0])

	def test_patch_turns_empty_means_all_on_for_the_seeded_campus_only(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		frappe.db.set_value("Wikify Filter", "Campus", "empty_means_all", 0)
		make_filter("Campus", empty_label="All campuses")

		empty_campus_means_all.execute()
		empty_campus_means_all.execute()

		self.assertEqual(
			frappe.get_all("Wikify Filter", filters={"empty_means_all": 1}, pluck="name"), ["Campus"]
		)

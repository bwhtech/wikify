# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.share import add as share
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.api import categories as categories_api
from wikify.api import projects as projects_api
from wikify.categories import PAGE_LEVEL, PROJECT, SECTION, get_values, set_values, values_of
from wikify.patches.v1_6 import (
	empty_campus_means_all,
	project_default_filters,
	seed_document_types,
	seed_tags_filter,
)
from wikify.tests._projects import make_file, make_project, make_user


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
				"pdf": make_file("handbook.pdf"),
				"project": project,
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
	def test_values_are_grouped_by_filter(self):
		set_values(self.imp, self.department, [self.finance])
		set_values(self.imp, self.campus, [self.north, self.south])

		self.assertEqual(
			get_values([self.imp]),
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

		found = categories_api.get_values("Wikify Import", self.imp)
		self.assertEqual(found, {"can_write": False, "values": {self.campus: [self.north]}})
		with self.assertRaises(frappe.PermissionError):
			categories_api.set_values("Wikify Import", self.imp, self.campus, [self.south])


class TestProjectDefaults(CategoriesTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			"Wikify Filter", {"name": ["in", [self.department, self.campus]]}, "set_on_project", 1
		)
		self.topic = make_filter("Topic")
		self.hostel = make_value(self.topic, "Hostel")
		self.defaults = {self.department: [self.finance], self.campus: [self.north, self.south]}
		projects_api.update_project(self.project, defaults=self.defaults)

	def test_a_new_document_copies_the_project_defaults(self):
		imp = make_import(self.project)

		self.assertEqual(get_values([imp]), {imp: self.defaults})
		self.assertEqual(get_values([self.imp]), {})

	def test_a_project_created_with_defaults_gives_them_to_its_first_document(self):
		project = projects_api.create_project("Created with defaults", defaults=self.defaults)
		imp = make_import(project)

		self.assertEqual(get_values([imp]), {imp: self.defaults})

	def test_changing_one_document_leaves_the_project_and_other_documents_alone(self):
		changed, other = make_import(self.project), make_import(self.project)

		set_values(changed, self.department, [self.academic])
		set_values(changed, self.campus, [])

		self.assertEqual(get_values([changed]), {changed: {self.department: [self.academic]}})
		self.assertEqual(get_values([other]), {other: self.defaults})
		self.assertEqual(get_values([self.project], PROJECT), {self.project: self.defaults})

	def test_a_later_project_change_leaves_existing_documents_alone(self):
		before = make_import(self.project)

		categories_api.set_values(PROJECT, self.project, self.department, [self.academic])
		categories_api.set_values(PROJECT, self.project, self.campus, [])
		after = make_import(self.project)

		self.assertEqual(
			get_values([before, after]),
			{before: self.defaults, after: {self.department: [self.academic]}},
		)

	def test_a_new_document_keeps_the_values_it_comes_with(self):
		imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Handbook",
				"pdf": make_file("handbook.pdf"),
				"project": self.project,
				"categories": [{"category": self.academic}],
			}
		).insert()

		self.assertEqual(
			get_values([imp.name]),
			{imp.name: {self.department: [self.academic], self.campus: [self.north, self.south]}},
		)

	def test_a_filter_with_the_flag_off_is_neither_settable_nor_copied(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.set_values(PROJECT, self.project, self.topic, [self.hostel])

		categories_api.save_filter(self.campus, {"set_on_project": 0})
		imp = make_import(self.project)

		self.assertEqual(get_values([imp]), {imp: {self.department: [self.finance]}})

	def test_only_a_project_writer_sets_the_defaults(self):
		user = make_user("categories-reader@example.com")
		share(PROJECT, self.project, user, read=1)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

		found = categories_api.get_values(PROJECT, self.project)
		self.assertEqual(found, {"can_write": False, "values": self.defaults})
		with self.assertRaises(frappe.PermissionError):
			categories_api.set_values(PROJECT, self.project, self.campus, [])
		with self.assertRaises(frappe.PermissionError):
			projects_api.update_project(self.project, defaults={self.campus: []})

		frappe.set_user("Administrator")
		share(PROJECT, self.project, user, read=1, write=1)
		frappe.set_user(user)
		categories_api.set_values(PROJECT, self.project, self.campus, [])
		self.assertEqual(values_of(self.project, self.campus, PROJECT), [])

	def test_an_uploader_who_is_not_an_admin_gets_the_defaults(self):
		role = frappe.get_doc({"doctype": "Role", "role_name": f"Uploader {frappe.generate_hash()}"}).insert()
		add_permission("Wikify Import", role.name)
		update_permission_property("Wikify Import", role.name, 0, "create", 1)
		user = make_user("categories-uploader@example.com")
		frappe.get_doc("User", user).add_roles(role.name)
		share(PROJECT, self.project, user, read=1, write=1)
		self.addCleanup(frappe.clear_cache, doctype="Wikify Import")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

		imp = make_import(self.project)

		self.assertEqual(get_values([imp]), {imp: self.defaults})

	def test_only_documents_and_projects_hold_values(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.set_values("User", "Administrator", self.campus, [self.north])
		with self.assertRaises(frappe.ValidationError):
			categories_api.get_values("User", "Administrator")

	def test_merge_and_remove_change_the_project_defaults(self):
		categories_api.merge(self.south, self.north)
		self.assertEqual(values_of(self.project, self.campus, PROJECT), [self.north])

		categories_api.merge(self.finance, self.academic)
		self.assertEqual(values_of(self.project, self.department, PROJECT), [self.academic])

		categories_api.remove(self.north)
		self.assertEqual(values_of(self.project, self.campus, PROJECT), [])

	def test_counts_leave_out_the_projects(self):
		self.assertNotIn(self.finance, categories_api.document_counts())

	def test_one_value_only_is_refused_while_a_project_holds_two(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.save_filter(self.campus, {"allow_multiple": 0})

	def test_a_value_of_another_filter_is_refused_as_a_default(self):
		with self.assertRaises(frappe.ValidationError):
			projects_api.update_project(self.project, defaults={self.campus: [self.finance]})

		self.assertEqual(get_values([self.project], PROJECT), {self.project: self.defaults})


class TestPageLevelTags(CategoriesTestCase):
	def setUp(self):
		super().setUp()
		self.tags = make_filter("Tags", level=PAGE_LEVEL, allow_multiple=1, empty_label="Untagged")
		self.hostel = make_value(self.tags, "Hostel")
		self.fees = make_value(self.tags, "Fees")
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Handbook"}).insert(
			ignore_permissions=True
		)
		frappe.db.set_value("Wikify Import", self.imp, "source_document", self.sd.name)
		self.section = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": self.sd.name,
				"title": "Hostel Rules",
				"markdown": "Curfew is 10 PM.",
			}
		).insert(ignore_permissions=True)

	def test_section_holds_page_level_values_only(self):
		set_values(self.section.name, self.tags, [self.hostel, self.fees], SECTION)
		self.assertEqual(
			get_values([self.section.name], SECTION),
			{self.section.name: {self.tags: [self.hostel, self.fees]}},
		)
		with self.assertRaises(frappe.ValidationError):
			set_values(self.section.name, self.department, [self.finance], SECTION)
		with self.assertRaises(frappe.ValidationError):
			set_values(self.imp, self.tags, [self.hostel])
		with self.assertRaises(frappe.ValidationError):
			set_values(self.project, self.tags, [self.hostel], PROJECT)

	def test_section_permissions_follow_its_import(self):
		set_values(self.section.name, self.tags, [self.hostel], SECTION)
		user = make_user("section-tag-reader@example.com")
		share(PROJECT, self.project, user, read=1)
		share("Wikify Import", self.imp, user, read=1)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

		found = categories_api.get_values(SECTION, self.section.name)
		self.assertEqual(found, {"can_write": False, "values": {self.tags: [self.hostel]}})
		with self.assertRaises(frappe.PermissionError):
			categories_api.set_values(SECTION, self.section.name, self.tags, [self.fees])

		frappe.set_user("Administrator")
		share("Wikify Import", self.imp, user, read=1, write=1)
		frappe.set_user(user)
		categories_api.set_values(SECTION, self.section.name, self.tags, [self.fees])
		self.assertEqual(values_of(self.section.name, self.tags, SECTION), [self.fees])

	def test_merge_remove_and_counts_work_for_page_tags(self):
		tag = frappe.generate_hash(length=6)
		space = frappe.get_doc(
			{"doctype": "Wiki Space", "space_name": f"CountSpace {tag}", "route": f"count-{tag}"}
		).insert(ignore_permissions=True)
		wiki_one = frappe.get_doc(
			{
				"doctype": "Wiki Document",
				"title": "Hostel Rules",
				"wiki_space": space.name,
				"parent_wiki_document": space.root_group,
				"is_group": 0,
				"content": "Curfew",
			}
		).insert(ignore_permissions=True)
		wiki_two = frappe.get_doc(
			{
				"doctype": "Wiki Document",
				"title": "Mess",
				"wiki_space": space.name,
				"parent_wiki_document": space.root_group,
				"is_group": 0,
				"content": "Breakfast",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Source Section", self.section.name, "wiki_document", wiki_one.name)
		second = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": self.sd.name,
				"title": "Mess",
				"markdown": "Breakfast at 8 AM.",
				"wiki_document": wiki_two.name,
			}
		).insert(ignore_permissions=True)
		unbuilt = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": self.sd.name,
				"title": "Unbuilt Section",
				"markdown": "Not generated yet.",
			}
		).insert(ignore_permissions=True)
		excluded = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": self.sd.name,
				"title": "Excluded Section",
				"markdown": "Hidden.",
				"include_in_wiki": 0,
				"wiki_document": wiki_two.name,
			}
		).insert(ignore_permissions=True)
		set_values(self.section.name, self.tags, [self.hostel, self.fees], SECTION)
		set_values(second.name, self.tags, [self.fees], SECTION)
		set_values(unbuilt.name, self.tags, [self.hostel], SECTION)
		set_values(excluded.name, self.tags, [self.hostel], SECTION)

		filters = categories_api.get_filters(with_counts=True)
		tag_filter = next(f for f in filters if f["name"] == self.tags)
		counts = {v["name"]: v["documents"] for v in tag_filter["values"]}
		self.assertEqual(counts, {self.hostel: 1, self.fees: 2})

		categories_api.merge(self.fees, self.hostel)
		self.assertEqual(values_of(self.section.name, self.tags, SECTION), [self.hostel])
		self.assertEqual(values_of(second.name, self.tags, SECTION), [self.hostel])

		categories_api.remove(self.hostel)
		self.assertEqual(values_of(self.section.name, self.tags, SECTION), [])

	def test_page_filter_never_sets_project_defaults(self):
		doc = frappe.get_doc("Wikify Filter", self.tags)
		doc.set_on_project = 1
		doc.save()
		self.assertEqual(doc.set_on_project, 0)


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
			with self.assertRaises(frappe.PermissionError):
				make_value(self.campus, "West Campus")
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
			self.campus,
			{"label": label, "show_in_list": 1, "empty_means_all": 1, "set_on_project": 1},
		)

		self.assertEqual(name, label)
		self.assertEqual(
			frappe.db.get_value("Wikify Filter", name, ["show_in_list", "empty_means_all", "set_on_project"]),
			(1, 1, 1),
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
	def test_seeds_five_filters_only_when_empty(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		categories.seed_filters()

		filters = frappe.get_all(
			"Wikify Filter",
			fields=["label", "level", "allow_multiple", "empty_label", "empty_means_all", "set_on_project"],
			order_by="sort_order asc",
		)
		self.assertEqual(
			[row.label for row in filters], ["Department", "Campus", "Category", "Document type", "Tags"]
		)
		self.assertEqual(
			[row.level for row in filters], ["Document", "Document", "Document", "Document", "Page"]
		)
		self.assertEqual([row.allow_multiple for row in filters], [0, 1, 1, 0, 1])
		self.assertEqual(filters[1].empty_label, "All campuses")
		self.assertEqual(filters[4].empty_label, "Untagged")
		self.assertEqual([row.empty_means_all for row in filters], [0, 1, 0, 0, 0])
		self.assertEqual([row.set_on_project for row in filters], [1, 1, 0, 0, 0])

	def test_patch_adds_tags_filter_once_on_existing_site(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		frappe.db.delete("Wikify Filter", {"name": "Tags"})

		seed_tags_filter.execute()
		seed_tags_filter.execute()

		tags = frappe.get_all("Wikify Filter", filters={"level": PAGE_LEVEL}, fields=["name", "sort_order"])
		self.assertEqual([row.name for row in tags], ["Tags"])
		self.assertEqual(tags[0].sort_order, 5)

	def test_patch_uses_fallback_name_when_document_tags_filter_exists(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		frappe.db.delete("Wikify Filter", {"name": "Tags"})
		frappe.get_doc({"doctype": "Wikify Filter", "label": "Tags", "level": "Document"}).insert()

		seed_tags_filter.execute()

		page_filters = frappe.get_all("Wikify Filter", filters={"level": PAGE_LEVEL}, pluck="name")
		self.assertEqual(page_filters, ["Page tags"])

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

	def test_patch_turns_set_on_project_on_for_the_seeded_department_and_campus_only(self):
		frappe.db.delete("Wikify Filter")
		categories.seed_filters()
		frappe.db.set_value("Wikify Filter", {"set_on_project": 1}, "set_on_project", 0)
		make_filter("Campus", empty_label="All campuses")

		project_default_filters.execute()
		project_default_filters.execute()

		self.assertEqual(
			frappe.get_all(
				"Wikify Filter", filters={"set_on_project": 1}, pluck="name", order_by="sort_order asc"
			),
			["Department", "Campus"],
		)


class TestSeedValues(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Wikify Filter")
		frappe.db.delete("Wikify Category")
		categories.seed_filters()
		self.seeded = [
			("Document type", label)
			for label in (
				"Policy",
				"Rules",
				"Handbook",
				"Procedure",
				"Circular",
				"Form",
				"Report",
				"Brochure",
			)
		]

	def values(self) -> list[tuple[str, str]]:
		return [
			(row.filter, row.label) for row in frappe.get_all("Wikify Category", fields=["filter", "label"])
		]

	def test_only_document_type_gets_values(self):
		categories.seed_filters()

		self.assertCountEqual(self.values(), self.seeded)

	def test_patch_fills_an_empty_document_type_once(self):
		frappe.db.delete("Wikify Category")

		seed_document_types.execute()
		seed_document_types.execute()

		self.assertCountEqual(self.values(), self.seeded)

	def test_patch_leaves_the_list_of_an_admin_alone(self):
		frappe.db.delete("Wikify Category")
		make_value("Document type", "Memo")

		seed_document_types.execute()

		self.assertEqual(self.values(), [("Document type", "Memo")])

	def test_patch_skips_a_site_without_the_filter(self):
		frappe.db.delete("Wikify Category")
		frappe.db.delete("Wikify Filter")

		seed_document_types.execute()

		self.assertEqual(self.values(), [])

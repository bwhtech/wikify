# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import json
from unittest.mock import patch

import frappe
from frappe.share import add as share
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.api import categories as categories_api
from wikify.categories import effective_values, set_values, values_of
from wikify.engine.categorize import Pick
from wikify.engine.store import apply_picks
from wikify.jobs import categorize as categorize_job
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


class TestApplyPicks(CategoriesTestCase):
	def links(self):
		return frappe.get_all(
			"Wikify Category Link",
			filters={"parent": self.imp},
			fields=["filter", "category", "added_by", "page_no", "evidence"],
			order_by="idx asc",
		)

	def test_picks_never_touch_a_filter_the_user_set(self):
		set_values("Wikify Import", self.imp, self.campus, [self.south])

		apply_picks(
			self.imp,
			[
				Pick(self.campus, "North Campus", False, 2, "north hostels"),
				Pick(self.department, "Finance", False, 1, "Finance office"),
			],
		)

		self.assertEqual(
			[(row.filter, row.category, row.added_by) for row in self.links()],
			[(self.campus, self.south, "User"), (self.department, self.finance, "Wikify")],
		)

	def test_new_values_wait_for_review_and_old_picks_are_replaced(self):
		apply_picks(self.imp, [Pick(self.department, "Finance", False, 1, "Finance office")])

		stored = apply_picks(self.imp, [Pick(self.campus, "East Campus", True, 3, "east wing")])

		[link] = self.links()
		self.assertEqual((link.filter, link.page_no, link.evidence), (self.campus, 3, "east wing"))
		value = frappe.get_doc("Wikify Category", link.category)
		self.assertEqual((value.label, value.added_by, value.needs_review), ("East Campus", "Wikify", 1))
		self.assertEqual(value.created_from, self.imp)
		self.assertTrue(stored[0]["is_new"])

	def test_a_pick_matching_an_existing_label_reuses_it(self):
		stored = apply_picks(self.imp, [Pick(self.campus, "north campus", True, 1, "north")])

		self.assertEqual(stored[0]["category"], self.north)
		self.assertFalse(stored[0]["is_new"])


class TestCategorizeJob(CategoriesTestCase):
	def categorize(self, call_model):
		with (
			patch("wikify.jobs.categorize.log") as log,
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.jobs.categorize.call_model", call_model),
			patch("wikify.engine.store.get_category_filters", return_value=[self.campus_spec()]),
		):
			categorize_job.categorize(self.imp)
		return [call.kwargs for call in log.call_args_list]

	def campus_spec(self):
		return {
			"name": self.campus,
			"description": "",
			"allow_multiple": 1,
			"ai_can_add": 0,
			"values": ["North Campus"],
		}

	def test_logs_the_picks_and_the_labels_it_did_not_add(self):
		answer = {
			"picks": [
				{"filter": self.campus, "value": "North Campus", "page_no": 2, "evidence": "north"},
				{"filter": self.campus, "value": "Riverside", "page_no": 2, "evidence": "river"},
			]
		}
		start, done = self.categorize(lambda prompt: json.dumps(answer))

		self.assertEqual((start["event"], done["event"]), ("categorize.start", "categorize.done"))
		self.assertEqual([found["value"] for found in done["meta"]["picks"]], ["North Campus"])
		self.assertEqual(done["meta"]["skipped"], [{"filter": self.campus, "value": "Riverside"}])
		self.assertEqual(values_of("Wikify Import", self.imp, self.campus), [self.north])

	def test_a_model_failure_logs_an_error_and_keeps_the_old_values(self):
		apply_picks(self.imp, [Pick(self.campus, "South Campus", False, 1, "south")])

		def fail(prompt):
			raise TimeoutError("model timed out")

		_, error = self.categorize(fail)

		self.assertEqual(error["event"], "categorize.error")
		self.assertEqual(error["meta"], {"error": "model timed out"})
		self.assertEqual(values_of("Wikify Import", self.imp, self.campus), [self.south])


class TestSuggestAgain(CategoriesTestCase):
	def test_enqueues_one_sort_job_on_the_long_queue(self):
		frappe.db.set_value("Wikify Import", self.imp, "source_document", self.make_document())
		with patch("frappe.enqueue") as enqueue:
			categories_api.suggest_again(self.imp)

		self.assertEqual(enqueue.call_args.args[0], "wikify.jobs.categorize.run")
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.kwargs["job_id"], categorize_job.job_id(self.imp))

	def test_refuses_an_import_that_has_not_been_read(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.suggest_again(self.imp)

	def make_document(self):
		return (
			frappe.get_doc({"doctype": "Source Document", "title": "Handbook", "import": self.imp})
			.insert(ignore_permissions=True)
			.name
		)


class TestValueAdmin(CategoriesTestCase):
	def test_merge_moves_links_once_and_deletes_the_value(self):
		other = make_import(self.project)
		finance_dup = make_value(self.department, "Finance Office")
		set_values("Wikify Import", self.imp, self.campus, [self.north, self.south])
		set_values("Wikify Import", other, self.campus, [self.south])

		categories_api.merge(self.south, self.north)

		self.assertEqual(values_of("Wikify Import", self.imp, self.campus), [self.north])
		self.assertEqual(values_of("Wikify Import", other, self.campus), [self.north])
		self.assertFalse(frappe.db.exists("Wikify Category", self.south))
		with self.assertRaises(frappe.ValidationError):
			categories_api.merge(finance_dup, self.north)

	def test_remove_takes_the_value_off_documents_and_keeps_them(self):
		set_values("Wikify Project", self.project, self.campus, [self.north, self.south])

		categories_api.remove(self.north)

		self.assertEqual(values_of("Wikify Project", self.project, self.campus), [self.south])
		self.assertFalse(frappe.db.exists("Wikify Category", self.north))
		self.assertTrue(frappe.db.exists("Wikify Import", self.imp))

	def test_counts_documents_by_effective_values(self):
		other = make_import(self.project)
		set_values("Wikify Project", self.project, self.department, [self.finance])
		set_values("Wikify Import", other, self.department, [self.academic])

		counts = categories_api.document_counts()

		self.assertEqual(counts[self.finance], 1)
		self.assertEqual(counts[self.academic], 1)

	def test_keep_and_rename(self):
		value = make_value(self.department, "Fnance Office", added_by="Wikify", needs_review=1)

		categories_api.keep(value)
		categories_api.rename(value, "Finance Office")

		row = frappe.db.get_value("Wikify Category", value, ["label", "needs_review"], as_dict=True)
		self.assertEqual((row.label, row.needs_review), ("Finance Office", 0))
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
		set_values("Wikify Import", self.imp, self.campus, [self.north])
		label = f"Site {frappe.generate_hash(length=6)}"

		name = categories_api.save_filter(self.campus, {"label": label, "show_in_list": 1})

		self.assertEqual(name, label)
		self.assertEqual(frappe.db.get_value("Wikify Filter", name, "show_in_list"), 1)
		self.assertEqual(frappe.db.get_value("Wikify Category", self.north, "filter"), name)
		self.assertEqual(values_of("Wikify Import", self.imp, name), [self.north])

	def test_one_value_only_when_no_document_holds_two(self):
		set_values("Wikify Import", self.imp, self.campus, [self.north, self.south])

		with self.assertRaises(frappe.ValidationError):
			categories_api.save_filter(self.campus, {"allow_multiple": 0})

		set_values("Wikify Import", self.imp, self.campus, [self.north])
		categories_api.save_filter(self.campus, {"allow_multiple": 0})
		self.assertEqual(frappe.db.get_value("Wikify Filter", self.campus, "allow_multiple"), 0)

	def test_delete_only_an_empty_filter(self):
		with self.assertRaises(frappe.ValidationError):
			categories_api.delete_filter(self.department)

		empty = make_filter("Audience")
		categories_api.delete_filter(empty)
		self.assertFalse(frappe.db.exists("Wikify Filter", empty))


class TestSortExisting(CategoriesTestCase):
	def test_queues_imports_that_wikify_has_not_sorted(self):
		read = make_import(self.project)
		frappe.db.set_value("Wikify Import", read, "source_document", self.make_document(read))
		sorted_import = make_import(self.project)
		frappe.db.set_value(
			"Wikify Import", sorted_import, "source_document", self.make_document(sorted_import)
		)
		apply_picks(sorted_import, [Pick(self.department, "Finance", False, 1, "Finance office")])

		self.assertIn(read, categorize_job.unsorted_imports())
		self.assertNotIn(sorted_import, categorize_job.unsorted_imports())
		self.assertNotIn(self.imp, categorize_job.unsorted_imports())
		with patch("frappe.enqueue") as enqueue:
			self.assertGreaterEqual(categories_api.sort_existing(), 1)
		self.assertEqual(enqueue.call_args.kwargs["job_id"], "wikify_sort_existing")

	def make_document(self, import_name):
		return (
			frappe.get_doc({"doctype": "Source Document", "title": "Handbook", "import": import_name})
			.insert(ignore_permissions=True)
			.name
		)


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

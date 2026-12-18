# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.share import add as share

from wikify.api.home import excerpt, get_home
from wikify.categories import set_values
from wikify.tests._projects import make_project, make_user
from wikify.tests.test_categories import CategoriesTestCase, make_import


def add_page(space: str, parent: str, title: str, published: int = 1, is_group: int = 0) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Wiki Document",
				"title": title,
				"wiki_space": space,
				"parent_wiki_document": parent,
				"is_group": is_group,
				"is_published": published,
				"content": f"# {title}\n\nAbout **{title}**.",
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


class TestHome(CategoriesTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Wikify Filter", self.campus, "show_in_numbers", 1)
		tag = frappe.generate_hash(length=6)
		self.space = frappe.get_doc(
			{"doctype": "Wiki Space", "space_name": f"Home {tag}", "route": f"home-{tag}"}
		).insert(ignore_permissions=True)
		self.other_project = make_project()
		self.other_imp = make_import(self.other_project)
		self.publish(self.imp, ["Fees", "Refund policy", "Scholarships"])
		self.publish(self.other_imp, ["Hostel rules", "Mess timings"])
		set_values(self.imp, self.department, [self.finance])
		set_values(self.imp, self.campus, [self.north, self.south])
		set_values(self.other_imp, self.department, [self.academic])
		set_values(self.other_imp, self.campus, [self.south])
		self.addCleanup(frappe.set_user, "Administrator")

	def publish(self, imp: str, titles: list[str]) -> None:
		root = add_page(self.space.name, self.space.root_group, imp, is_group=1)
		for title in titles:
			add_page(self.space.name, root, title)
		add_page(self.space.name, root, f"Draft of {imp}", published=0)
		source = frappe.get_doc({"doctype": "Source Document", "title": imp, "wiki_root_group": root}).insert(
			ignore_permissions=True
		)
		frappe.db.set_value("Wikify Import", imp, {"status": "Published", "source_document": source.name})

	def home(self, search=None, start=0, limit=50, **filters):
		filters.setdefault("project", [self.project, self.other_project])
		return get_home(filters, search, start, limit)

	def key(self, filter_name):
		return frappe.scrub(filter_name)

	def number(self, result, key):
		return next(item for item in result["numbers"] if item["key"] == key)

	def option(self, result, key, value):
		group = next(group for group in result["groups"] if group["key"] == key)
		return next(option for option in group["options"] if option["name"] == value)

	def test_lists_published_pages_only(self):
		titles = {page["title"] for page in self.home()["pages"]}
		self.assertEqual(titles, {"Fees", "Refund policy", "Scholarships", "Hostel rules", "Mess timings"})

	def test_an_import_in_review_is_not_listed(self):
		frappe.db.set_value("Wikify Import", self.other_imp, "status", "In Review")
		self.assertEqual(len(self.home()["pages"]), 3)

	def test_values_inside_a_filter_are_or_and_filters_are_and(self):
		result = self.home(
			**{self.key(self.department): [self.finance, self.academic], self.key(self.campus): self.north}
		)
		self.assertEqual({page["import"]["name"] for page in result["pages"]}, {self.imp})
		self.assertEqual(self.number(result, "pages")["value"], 3)
		self.assertEqual(self.number(result, "documents")["value"], 1)

	def test_option_counts_keep_the_other_filters(self):
		result = self.home(**{self.key(self.campus): [self.south], self.key(self.department): [self.finance]})
		self.assertEqual(self.option(result, self.key(self.department), self.academic)["count"], 2)
		self.assertEqual(self.option(result, self.key(self.campus), self.north)["count"], 3)
		self.assertEqual(self.option(result, self.key(self.campus), self.south)["count"], 3)

	def test_an_empty_value_matches_every_value_only_when_the_filter_says_so(self):
		frappe.db.set_value("Wikify Filter", self.campus, "empty_means_all", 1)
		set_values(self.imp, self.campus, [])
		set_values(self.imp, self.department, [])

		result = self.home(**{self.key(self.campus): [self.north]})
		self.assertEqual({page["import"]["name"] for page in result["pages"]}, {self.imp})
		self.assertEqual(self.option(result, self.key(self.campus), self.north)["count"], 3)
		self.assertEqual(self.option(result, self.key(self.campus), self.south)["count"], 5)

		result = self.home(**{self.key(self.department): [self.finance]})
		self.assertEqual(result["pages"], [])
		self.assertEqual(self.option(result, self.key(self.department), self.finance)["count"], 0)

	def test_an_empty_value_still_needs_the_other_filters_to_match(self):
		frappe.db.set_value("Wikify Filter", self.campus, "empty_means_all", 1)
		set_values(self.imp, self.campus, [])

		result = self.home(**{self.key(self.campus): [self.north], self.key(self.department): [self.finance]})
		self.assertEqual({page["import"]["name"] for page in result["pages"]}, {self.imp})

		result = self.home(
			**{self.key(self.campus): [self.north], self.key(self.department): [self.academic]}
		)
		self.assertEqual(result["pages"], [])
		self.assertEqual(self.option(result, self.key(self.campus), self.north)["count"], 0)

	def test_numbers_count_only_the_values_documents_hold(self):
		frappe.db.set_value("Wikify Filter", self.campus, "empty_means_all", 1)
		set_values(self.imp, self.campus, [])

		campuses = self.number(self.home(), self.key(self.campus))
		self.assertEqual((campuses["value"], campuses["total"]), (1, 2))
		self.assertEqual(campuses["top"]["count"], 2)

	def test_numbers_count_distinct_values_and_name_the_top_one(self):
		campuses = self.number(self.home(), self.key(self.campus))
		self.assertEqual((campuses["value"], campuses["total"]), (2, 2))
		self.assertEqual(campuses["top"]["count"], 5)

	def test_search_narrows_pages_and_counts(self):
		result = self.home(search="POLICY")
		self.assertEqual([page["title"] for page in result["pages"]], ["Refund policy"])
		self.assertEqual(self.option(result, self.key(self.department), self.finance)["count"], 1)
		self.assertEqual(self.number(result, "pages")["value"], 1)

	def test_unknown_keys_and_values_are_ignored(self):
		result = self.home(nonsense=["x"], **{self.key(self.campus): ["not-a-value"]})
		self.assertEqual(len(result["pages"]), 5)

	def test_load_more_pages_through_the_list(self):
		first = self.home(limit=3)
		rest = self.home(start=3, limit=3)
		self.assertTrue(first["has_more"])
		self.assertFalse(rest["has_more"])
		self.assertEqual(len({page["name"] for page in first["pages"] + rest["pages"]}), 5)

	def test_rows_carry_their_import_values_and_excerpt(self):
		page = next(page for page in self.home()["pages"] if page["title"] == "Fees")
		self.assertEqual(page["import"]["name"], self.imp)
		self.assertEqual(page["excerpt"], "Fees About Fees.")
		self.assertEqual(
			[value["name"] for value in page["values"][self.key(self.campus)]], [self.north, self.south]
		)

	def test_excerpt_decodes_entities(self):
		self.assertEqual(excerpt("# Fees &amp; dues\n\nTom's *rate* & more"), "Fees & dues Tom's rate & more")

	def test_a_reader_sees_only_pages_of_imports_they_can_read(self):
		user = make_user("home-reader@example.com")
		share("Wikify Project", self.other_project, user, read=1)
		share("Wikify Import", self.other_imp, user, read=1)
		frappe.set_user(user)

		result = get_home()
		self.assertEqual({page["import"]["name"] for page in result["pages"]}, {self.other_imp})
		self.assertEqual(self.number(result, "pages")["total"], 2)
		self.assertEqual([option["name"] for option in result["groups"][0]["options"]], [self.other_project])

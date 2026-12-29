# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import frappe
from frappe.share import add as share

from wikify.api.home import get_home
from wikify.categories import PAGE_LEVEL, SECTION, set_values
from wikify.home.pages import excerpt
from wikify.tests._projects import make_project, make_user
from wikify.tests.test_categories import CategoriesTestCase, make_filter, make_import, make_value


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

	def test_group_variance_reflects_all_matching_pages_not_just_first_window(self):
		# First window of 2 pages may come from a single document, but groups must still report
		# full-scope variance so document subtitles and metadata columns do not appear only after Load more.
		first = self.home(limit=2)
		by_key = {group["key"]: group for group in first["groups"]}
		self.assertTrue(by_key["document"]["varies"])
		self.assertTrue(by_key[self.key(self.department)]["has_values"])
		self.assertTrue(by_key[self.key(self.department)]["varies"])
		self.assertTrue(by_key[self.key(self.campus)]["has_values"])
		self.assertTrue(by_key[self.key(self.campus)]["varies"])

		single_doc = self.home(document=[self.imp])
		single_by_key = {group["key"]: group for group in single_doc["groups"]}
		self.assertFalse(single_by_key["document"]["varies"])
		self.assertFalse(single_by_key[self.key(self.department)]["varies"])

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

	def test_page_level_tags_filter_individual_wiki_pages_within_a_document(self):
		tags = make_filter("Tags", level=PAGE_LEVEL, allow_multiple=1, show_in_list=1, empty_label="Untagged")
		billing = make_value(tags, "Billing")
		aid = make_value(tags, "Financial Aid")
		housing = make_value(tags, "Housing")

		source_one = frappe.db.get_value("Wikify Import", self.imp, "source_document")
		source_two = frappe.db.get_value("Wikify Import", self.other_imp, "source_document")
		pages_one = {
			row["title"]: row["name"] for row in self.home()["pages"] if row["import"]["name"] == self.imp
		}
		pages_two = {
			row["title"]: row["name"]
			for row in self.home()["pages"]
			if row["import"]["name"] == self.other_imp
		}

		def link_section(source: str, wiki_doc: str, title: str, tag_ids: list[str]) -> None:
			sec = frappe.get_doc(
				{
					"doctype": "Source Section",
					"source_document": source,
					"title": title,
					"markdown": title,
					"wiki_document": wiki_doc,
				}
			).insert(ignore_permissions=True)
			set_values(sec.name, tags, tag_ids, SECTION)

		link_section(source_one, pages_one["Fees"], "Fees", [billing])
		link_section(source_one, pages_one["Refund policy"], "Refund policy", [billing, aid])
		link_section(source_one, pages_one["Scholarships"], "Scholarships", [aid])
		link_section(source_two, pages_two["Hostel rules"], "Hostel rules", [housing])

		tag_key = self.key(tags)
		result = self.home(**{tag_key: [billing]})
		self.assertEqual({page["title"] for page in result["pages"]}, {"Fees", "Refund policy"})
		self.assertEqual(self.number(result, "pages")["value"], 2)
		self.assertEqual(self.number(result, "documents")["value"], 1)
		self.assertEqual(self.option(result, self.key(self.department), self.finance)["count"], 2)
		self.assertEqual(self.option(result, self.key(self.department), self.academic)["count"], 0)
		self.assertEqual(self.option(result, tag_key, billing)["count"], 2)
		self.assertEqual(self.option(result, tag_key, aid)["count"], 2)
		self.assertEqual(self.option(result, tag_key, housing)["count"], 1)

		# OR within Tags + AND across Department and Tags
		combined = self.home(**{tag_key: [aid, housing], self.key(self.department): [self.academic]})
		self.assertEqual([page["title"] for page in combined["pages"]], ["Hostel rules"])
		self.assertEqual(
			[v["name"] for v in combined["pages"][0]["values"][tag_key]],
			[housing],
		)

	def test_page_level_tags_work_on_group_overview_pages(self):
		tags = make_filter("Tags", level=PAGE_LEVEL, allow_multiple=1, show_in_list=1)
		housing = make_value(tags, "Housing")
		source = frappe.db.get_value("Wikify Import", self.other_imp, "source_document")
		root = frappe.db.get_value("Source Document", source, "wiki_root_group")

		group_wiki = add_page(self.space.name, root, "Hostel Chapter", published=1, is_group=1)
		group_sec = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": source,
				"title": "Hostel Chapter",
				"is_group": 1,
				"markdown": "Overview of hostel life.",
				"wiki_document": group_wiki,
			}
		).insert(ignore_permissions=True)
		overview_wiki = (
			frappe.get_doc(
				{
					"doctype": "Wiki Document",
					"title": "Overview",
					"wiki_space": self.space.name,
					"parent_wiki_document": group_wiki,
					"is_group": 0,
					"is_published": 1,
					"route": f"{self.space.route}/overview-{group_sec.name}",
					"slug": f"overview-{group_sec.name}",
					"content": "Overview of hostel life.",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		set_values(group_sec.name, tags, [housing], SECTION)

		tag_key = self.key(tags)
		result = self.home(**{tag_key: [housing]})
		self.assertEqual([page["name"] for page in result["pages"]], [overview_wiki])
		self.assertEqual([v["name"] for v in result["pages"][0]["values"][tag_key]], [housing])

	def test_auto_level_starts_project_wise_with_rollup_counts_and_tags(self):
		tags = make_filter("Tags", level=PAGE_LEVEL, allow_multiple=1, show_in_list=1, empty_label="Untagged")
		billing = make_value(tags, "Billing")
		aid = make_value(tags, "Financial Aid")
		frappe.db.set_value("Wikify Project", self.project, "description", "Tuition and fee policies")

		source_one = frappe.db.get_value("Wikify Import", self.imp, "source_document")
		pages_one = {
			row["title"]: row["name"] for row in self.home()["pages"] if row["import"]["name"] == self.imp
		}
		for title, tag_ids in (("Fees", [billing]), ("Refund policy", [billing, aid])):
			sec = frappe.get_doc(
				{
					"doctype": "Source Section",
					"source_document": source_one,
					"title": title,
					"markdown": title,
					"wiki_document": pages_one[title],
				}
			).insert(ignore_permissions=True)
			set_values(sec.name, tags, tag_ids, SECTION)

		landing = get_home(by="auto")
		self.assertEqual(landing["resolved_by"], "project")
		self.assertEqual(landing["auto_reason"], "default")
		self.assertEqual(landing["pages"], [])

		result = get_home({"project": [self.project, self.other_project]}, by="auto")
		self.assertEqual(result["resolved_by"], "project")
		self.assertEqual(result["auto_reason"], "filtered_projects")
		self.assertEqual(result["rows_total"], 2)
		self.assertEqual(result["pages"], [])

		by_name = {row["name"]: row for row in result["rows"]}
		proj_row = by_name[self.project]
		self.assertEqual(proj_row["document_count"], 1)
		self.assertEqual(proj_row["page_count"], 3)
		self.assertEqual(proj_row["subtitle"], "Tuition and fee policies")
		self.assertEqual(proj_row["filter_key"], "project")
		self.assertEqual([t["name"] for t in proj_row["tags"]], [billing, aid])
		self.assertEqual(proj_row["tag_count"], 2)
		self.assertEqual(by_name[self.other_project]["page_count"], 2)

	def test_auto_drill_down_project_to_document_to_pages(self):
		second_imp = make_import(self.project)
		self.publish(second_imp, ["Late fee waiver"])
		set_values(second_imp, self.department, [self.finance])
		set_values(second_imp, self.campus, [self.north])

		proj_view = get_home({"project": [self.project]}, by="auto")
		self.assertEqual(proj_view["resolved_by"], "document")
		self.assertEqual(proj_view["auto_reason"], "single_project")
		self.assertEqual(proj_view["pages"], [])
		self.assertEqual({row["name"] for row in proj_view["rows"]}, {self.imp, second_imp})
		counts = {row["name"]: row["page_count"] for row in proj_view["rows"]}
		self.assertEqual(counts[self.imp], 3)
		self.assertEqual(counts[second_imp], 1)

		doc_view = get_home({"project": [self.project], "document": [second_imp]}, by="auto")
		self.assertEqual(doc_view["resolved_by"], "pages")
		self.assertEqual(doc_view["auto_reason"], "single_document")
		self.assertEqual([p["title"] for p in doc_view["pages"]], ["Late fee waiver"])

		single_doc_proj = get_home({"project": [self.other_project]}, by="auto")
		self.assertEqual(single_doc_proj["resolved_by"], "pages")
		self.assertEqual(single_doc_proj["auto_reason"], "single_document")
		self.assertEqual({p["title"] for p in single_doc_proj["pages"]}, {"Hostel rules", "Mess timings"})

	def test_page_level_tag_filter_and_search_jump_directly_to_pages(self):
		tags = make_filter("Tags", level=PAGE_LEVEL, allow_multiple=1, show_in_list=1)
		billing = make_value(tags, "Billing")
		source_one = frappe.db.get_value("Wikify Import", self.imp, "source_document")
		pages_one = {
			row["title"]: row["name"] for row in self.home()["pages"] if row["import"]["name"] == self.imp
		}
		sec = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": source_one,
				"title": "Fees",
				"markdown": "Fees",
				"wiki_document": pages_one["Fees"],
			}
		).insert(ignore_permissions=True)
		set_values(sec.name, tags, [billing], SECTION)

		tag_view = get_home(
			{"project": [self.project, self.other_project], self.key(tags): [billing]}, by="auto"
		)
		self.assertEqual(tag_view["resolved_by"], "pages")
		self.assertEqual(tag_view["auto_reason"], "page_filter")
		self.assertEqual([p["title"] for p in tag_view["pages"]], ["Fees"])

		search_view = get_home({"project": [self.project, self.other_project]}, search="refund", by="auto")
		self.assertEqual(search_view["resolved_by"], "pages")
		self.assertEqual(search_view["auto_reason"], "search")
		self.assertEqual([p["title"] for p in search_view["pages"]], ["Refund policy"])

	def test_manual_browse_by_department_campus_and_tags_plus_facets_payload(self):
		tags = make_filter("Tags", level=PAGE_LEVEL, allow_multiple=1, show_in_list=1)
		billing = make_value(tags, "Billing")
		housing = make_value(tags, "Housing")
		source_one = frappe.db.get_value("Wikify Import", self.imp, "source_document")
		source_two = frappe.db.get_value("Wikify Import", self.other_imp, "source_document")
		pages_by_imp = {}
		for row in self.home()["pages"]:
			pages_by_imp.setdefault(row["import"]["name"], {})[row["title"]] = row["name"]

		for src, wiki_doc, title, t_ids in (
			(source_one, pages_by_imp[self.imp]["Fees"], "Fees", [billing]),
			(source_two, pages_by_imp[self.other_imp]["Hostel rules"], "Hostel rules", [housing]),
		):
			sec = frappe.get_doc(
				{
					"doctype": "Source Section",
					"source_document": src,
					"title": title,
					"markdown": title,
					"wiki_document": wiki_doc,
				}
			).insert(ignore_permissions=True)
			set_values(sec.name, tags, t_ids, SECTION)

		base_filters = {"project": [self.project, self.other_project]}
		dept_key = self.key(self.department)
		campus_key = self.key(self.campus)
		tags_key = self.key(tags)

		dept_view = get_home(base_filters, by=dept_key)
		self.assertEqual(dept_view["resolved_by"], dept_key)
		self.assertEqual(dept_view["auto_reason"], "manual")
		dept_rows = {row["name"]: row for row in dept_view["rows"]}
		self.assertEqual(dept_rows[self.finance]["page_count"], 3)
		self.assertEqual(dept_rows[self.finance]["project_count"], 1)
		self.assertEqual(dept_rows[self.academic]["page_count"], 2)

		frappe.db.set_value("Wikify Filter", self.campus, "empty_means_all", 1)
		set_values(self.imp, self.campus, [])
		campus_view = get_home(base_filters, by=campus_key)
		campus_rows = {row["name"]: row for row in campus_view["rows"]}
		self.assertEqual(campus_rows[self.north]["page_count"], 3)
		self.assertEqual(campus_rows[self.south]["page_count"], 5)

		tags_view = get_home(base_filters, by=tags_key)
		self.assertEqual(tags_view["resolved_by"], tags_key)
		self.assertEqual({row["name"] for row in tags_view["rows"]}, {billing, housing})

		facet_by_key = {f["key"]: f for f in tags_view["facets"]}
		self.assertIn("project", facet_by_key)
		self.assertIn("document", facet_by_key)
		self.assertIn("pages", facet_by_key)
		self.assertIn(dept_key, facet_by_key)
		self.assertIn(campus_key, facet_by_key)
		self.assertIn(tags_key, facet_by_key)
		self.assertEqual(facet_by_key["project"]["value"], 2)
		self.assertEqual(facet_by_key["document"]["value"], 2)
		self.assertEqual(facet_by_key["pages"]["value"], 5)
		self.assertEqual(facet_by_key[dept_key]["value"], 2)
		self.assertEqual(facet_by_key[tags_key]["value"], 2)

	def test_rollup_rows_pagination(self):
		base_filters = {"project": [self.project, self.other_project]}
		first = get_home(base_filters, start=0, limit=1, by="project")
		second = get_home(base_filters, start=1, limit=1, by="project")
		self.assertTrue(first["rows_has_more"])
		self.assertFalse(second["rows_has_more"])
		self.assertEqual(first["rows_total"], 2)
		self.assertEqual(len({r["name"] for r in first["rows"] + second["rows"]}), 2)

# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""The agent's filter tools, called the way Frappe Flow calls them."""

from __future__ import annotations

import frappe

from wikify import categories
from wikify.agent.context import describe_view
from wikify.categories import IMPORT, PROJECT, SECTION
from wikify.tests import _cleanup
from wikify.tests.test_flow_agent import ToolTestCase


class FilterToolTestCase(ToolTestCase):
	def setUp(self):
		super().setUp()
		self.suffix = frappe.generate_hash(length=6)
		self.department = self.make_filter("Department", ["Finance", "Accounts"], set_on_project=1)
		self.campus = self.make_filter("Campus", ["North", "South"], allow_multiple=1)
		self.imp = frappe.db.get_value(IMPORT, {"source_document": self.document})

	def make_filter(self, label: str, values: list[str], **settings) -> str:
		name = (
			frappe.get_doc({"doctype": "Wikify Filter", "label": f"{label} {self.suffix}", **settings})
			.insert()
			.name
		)
		self.addCleanup(_cleanup.delete_filter, name)
		for value in values:
			categories.ensure_value(name, value)
		return name

	def ok(self, tool: str, args: dict, user: str | None = None) -> str:
		result = self.call(user or self.manager, tool, args)
		self.assertFalse(result["is_error"], result)
		return result["content"]

	def error(self, tool: str, args: dict, user: str | None = None) -> str:
		result = self.call(user or self.manager, tool, args)
		self.assertTrue(result["is_error"], result)
		return result["content"]

	def card(self, tool: str, args: dict) -> dict:
		return self.call(self.manager, tool, args, mode="confirm")

	def labels(self, filter_name: str) -> list[str]:
		return frappe.get_all(
			"Wikify Category", filters={"filter": filter_name}, pluck="label", order_by="label asc"
		)

	def held(self, name: str, filter_name: str, doctype: str = IMPORT) -> list[str]:
		values = categories.values_of(name, filter_name, doctype)
		return [frappe.db.get_value("Wikify Category", value, "label") for value in values]

	def set_values(self, filter_name: str, labels: list[str], doctype: str = IMPORT) -> None:
		name = self.imp if doctype == IMPORT else self.project
		values = [categories.find_value(filter_name, label) for label in labels]
		categories.set_values(name, filter_name, values, doctype)


class TestFilterTools(FilterToolTestCase):
	def test_list_shows_settings_values_and_where_they_are_used(self):
		self.set_values(self.department, ["Finance"])
		self.set_values(self.department, ["Finance"], PROJECT)
		listed = self.ok("list_filters", {}, self.reader)
		self.assertIn(f"## {self.department}: one value per document", listed)
		self.assertIn(f"## {self.campus}: one or more values per document", listed)
		self.assertRegex(listed, r"- Finance `\w+` \(1 document, 1 project default\)")
		self.assertRegex(listed, r"- Accounts `\w+` \(not used\)")

		only = self.ok("list_filters", {"filter": self.campus.upper()})
		self.assertNotIn(self.department, only)

	def test_create_a_filter_with_its_values(self):
		label = f"Audience {self.suffix}"
		self.addCleanup(_cleanup.delete_filter, label)
		created = self.ok(
			"create_filter",
			{"label": label, "values": ["Staff", "Students"], "allow_multiple": True, "set_on_project": True},
		)
		self.assertIn(f"## {label}: one or more values per document", created)
		self.assertIn("set_on_project: on", created)
		self.assertEqual(self.labels(label), ["Staff", "Students"])
		self.assertIn("already exists", self.error("create_filter", {"label": label.lower()}))

	def test_edit_renames_a_filter_and_keeps_its_values(self):
		new_label = f"Division {self.suffix}"
		self.addCleanup(_cleanup.delete_filter, new_label)
		self.set_values(self.department, ["Finance"])
		saved = self.ok(
			"edit_filter", {"filter": self.department, "new_label": new_label, "show_in_list": True}
		)
		self.assertIn(f"## {new_label}", saved)
		self.assertIn("show_in_list: on", saved)
		self.assertIn("set_on_project: on", saved)
		self.assertEqual(self.held(self.imp, new_label), ["Finance"])

	def test_edit_refuses_one_value_while_a_document_has_two(self):
		self.set_values(self.campus, ["North", "South"])
		args = {"filter": self.campus, "allow_multiple": False}
		self.assertEqual(self.card("edit_filter", args), {"requires_confirmation": False})
		self.assertIn("more than one", self.error("edit_filter", args))

	def test_settings_that_would_not_be_saved_get_no_card(self):
		label = f"Audience {self.suffix}"
		for tool, args in (
			("create_filter", {"label": label, "level": "Page", "set_on_project": True}),
			("create_filter", {"label": label, "level": "Chapter"}),
			("edit_filter", {"filter": self.campus, "new_label": self.department}),
		):
			self.assertEqual(self.card(tool, args), {"requires_confirmation": False})

	def test_only_an_empty_filter_can_be_deleted(self):
		args = {"filter": self.campus}
		self.assertEqual(self.card("delete_filter", args), {"requires_confirmation": False})
		self.assertIn("still has 2 value(s)", self.error("delete_filter", args))

		empty = self.make_filter("Empty", [])
		self.assertTrue(self.card("delete_filter", {"filter": empty})["needs_user"])
		self.ok("delete_filter", {"filter": empty})
		self.assertFalse(frappe.db.exists("Wikify Filter", empty))

	def test_an_unknown_filter_names_the_ones_there_are(self):
		said = self.error("create_filter_values", {"filter": "Shoe size", "values": ["42"]})
		self.assertIn("no filter called 'Shoe size'", said)
		self.assertIn("The filters are: ", said)

	def test_cards_show_what_a_filter_gets(self):
		label = f"Audience {self.suffix}"
		cards = {
			"create_filter": (
				{"label": label, "values": ["Staff"], "show_in_list": True},
				f"Create the filter '{label}' for documents.\n\nIts values: 'Staff'",
			),
			"edit_filter": ({"filter": self.campus, "new_label": label}, f": '{self.campus}' → '{label}'"),
			"create_filter_values": (
				{"filter": self.campus, "values": ["North", "East"]},
				f"Add to the filter '{self.campus}': 'East'.",
			),
			"rename_filter_value": (
				{"filter": self.campus, "value": "North", "new_label": "East"},
				"Rename 'North' (not used) to 'East'",
			),
			"edit_project_defaults": (
				{"project": self.project, "filter": self.department, "add": ["Finance"]},
				": no value → Finance",
			),
		}
		for tool, (args, says) in cards.items():
			with self.subTest(tool):
				card = self.card(tool, args)
				self.assertTrue(card.get("needs_user"), card)
				self.assertIn(says, card["prompt"])
		self.assertEqual(self.labels(self.campus), ["North", "South"])
		self.assertFalse(frappe.db.exists("Wikify Filter", label))


class TestValueTools(FilterToolTestCase):
	def test_create_several_values_and_reuse_one_that_exists(self):
		said = self.ok(
			"create_filter_values", {"filter": self.department, "values": ["Library", " finance ", "Hostel"]}
		)
		self.assertIn("Created 'Library'", said)
		self.assertRegex(said, r"'Finance' `\w+` is already in")
		self.assertEqual(self.labels(self.department), ["Accounts", "Finance", "Hostel", "Library"])

	def test_rename_points_to_merge_when_the_name_is_taken(self):
		args = {"filter": self.department, "value": "Accounts"}
		self.ok("rename_filter_value", {**args, "new_label": "Billing"})
		self.assertEqual(self.labels(self.department), ["Billing", "Finance"])
		said = self.error("rename_filter_value", {**args, "value": "Billing", "new_label": "FINANCE"})
		self.assertIn("Use merge_filter_values to merge 'Billing' into it", said)

	def test_merge_moves_documents_and_project_defaults(self):
		self.set_values(self.department, ["Accounts"])
		self.set_values(self.department, ["Accounts"], PROJECT)
		args = {"filter": self.department, "sources": ["Accounts", "Finance"], "into": "Finance"}
		card = self.card("merge_filter_values", args)
		self.assertTrue(card["needs_user"])
		self.assertIn("Merge 'Accounts' (1 document, 1 project default) into 'Finance'", card["prompt"])

		self.ok("merge_filter_values", args)
		self.assertEqual(self.labels(self.department), ["Finance"])
		self.assertEqual(self.held(self.imp, self.department), ["Finance"])
		self.assertEqual(self.held(self.project, self.department, PROJECT), ["Finance"])

	def test_merge_into_a_new_name(self):
		args = {"filter": self.department, "sources": ["Accounts", "Finance"], "into": "Money"}
		self.assertIn("'Money' is new.", self.card("merge_filter_values", args)["prompt"])
		self.ok("merge_filter_values", args)
		self.assertEqual(self.labels(self.department), ["Money"])

	def test_a_merge_that_cannot_run_shows_no_card_and_changes_nothing(self):
		args = {"filter": self.department, "sources": ["Acounts"], "into": "Money"}
		self.assertEqual(self.card("merge_filter_values", args), {"requires_confirmation": False})
		said = self.error("merge_filter_values", args)
		self.assertIn("no value called 'Acounts'. Its values are: Accounts, Finance.", said)
		self.assertEqual(self.labels(self.department), ["Accounts", "Finance"])

	def test_delete_takes_the_value_off_its_documents(self):
		self.set_values(self.campus, ["North", "South"])
		args = {"filter": self.campus, "value": "North"}
		self.assertIn("Delete 'North' (1 document)", self.card("delete_filter_value", args)["prompt"])
		self.ok("delete_filter_value", args)
		self.assertEqual(self.held(self.imp, self.campus), ["South"])

	def test_page_tags_use_the_same_tools(self):
		tags = self.make_filter("Topics", ["Leave", "Holiday"], level=categories.PAGE_LEVEL)
		section = frappe.db.get_value("Source Section", {"source_document": self.document})
		categories.set_values(section, tags, [categories.find_value(tags, "Holiday")], SECTION)
		args = {"filter": tags, "sources": ["Holiday"], "into": "Leave"}
		self.assertIn("'Holiday' (1 page)", self.card("merge_filter_values", args)["prompt"])
		self.ok("merge_filter_values", args)
		self.assertEqual(self.held(section, tags, SECTION), ["Leave"])

	def test_a_tag_edit_that_fails_is_an_error(self):
		topic = self.make_filter("Topic", [], level=categories.PAGE_LEVEL)
		args = {"filter": topic, "wiki_documents": [self.page], "replace": ["Leave", "Holiday"]}
		self.assertIn("one value", self.error("edit_page_tags", args))


class TestDocumentValues(FilterToolTestCase):
	def test_set_change_and_clear_a_documents_values(self):
		args = {"documents": [self.document], "filter": self.department}
		project_name = frappe.db.get_value("Wikify Project", self.project, "project_name")
		title = f"Flow Handbook (project {project_name} `{self.project}`)"
		said = self.ok("edit_document_values", {**args, "add": ["finance"]})
		self.assertIn(f"- {title}: no value → Finance", said)
		said = self.ok("edit_document_values", {**args, "add": ["Accounts"]})
		self.assertIn(f"- {title}: Finance → Accounts", said)
		same = {**args, "replace": ["Accounts"]}
		self.assertEqual(self.card("edit_document_values", same), {"requires_confirmation": False})
		self.assertIn("Nothing changed", self.error("edit_document_values", same))
		self.ok("edit_document_values", {**args, "replace": []})
		self.assertEqual(self.held(self.imp, self.department), [])

	def test_a_filter_with_many_values_adds_and_removes(self):
		args = {"documents": [self.document], "filter": self.campus}
		self.ok("edit_document_values", {**args, "add": ["North", "South"]})
		self.ok("edit_document_values", {**args, "remove": ["North"]})
		self.assertEqual(self.held(self.imp, self.campus), ["South"])

	def test_one_call_changes_many_documents(self):
		other = self.make_draft_wiki()
		other_import = frappe.db.get_value(IMPORT, {"source_document": other})
		self.set_values(self.department, ["Finance"])
		args = {"documents": [self.document, other], "filter": self.department, "add": ["Finance"]}
		self.assertIn(f"Changed {self.department} on 1 of 2", self.ok("edit_document_values", args))
		args = {**args, "add": ["Accounts"]}
		card = self.card("edit_document_values", args)
		self.assertTrue(card["needs_user"])
		self.assertIn(f"Change '{self.department}' in 2 place(s):", card["prompt"])
		self.assertEqual(card["prompt"].count("• 'Flow Handbook' in the project "), 2)
		self.assertEqual(card["prompt"].count(": Finance → Accounts"), 2)
		self.assertEqual(self.held(self.imp, self.department), ["Finance"])
		self.ok("edit_document_values", args)
		for name in (self.imp, other_import):
			self.assertEqual(self.held(name, self.department), ["Accounts"])
			logged = frappe.get_all(
				"Import Log Entry", {"import": name, "stage": "assistant"}, pluck="message"
			)
			self.assertIn(f"Set {self.department} to Accounts", logged)

	def test_a_mistake_changes_no_document(self):
		other = self.make_draft_wiki()
		other_import = frappe.db.get_value(IMPORT, {"source_document": other})
		cases = {
			"no value called 'Finnance'": {"documents": [other], "add": ["Finnance"]},
			"No document has the id nope": {"documents": [other, "nope"], "add": ["Finance"]},
			"takes one value": {"documents": [other], "add": ["Finance", "Accounts"]},
			"Provide `add`": {"documents": [other]},
			"Pass `replace` alone": {"documents": [other], "add": ["Finance"], "replace": []},
		}
		for says, args in cases.items():
			with self.subTest(says):
				said = self.error("edit_document_values", {"filter": self.department, **args})
				self.assertIn(says, said)
				self.assertEqual(self.held(other_import, self.department), [])
		self.assertEqual(self.labels(self.department), ["Accounts", "Finance"])

	def test_tags_are_refused_on_a_document(self):
		tags = self.make_filter("Topics", ["Leave"], level=categories.PAGE_LEVEL)
		said = self.error(
			"edit_document_values", {"documents": [self.document], "filter": tags, "add": ["Leave"]}
		)
		self.assertIn("set on each wiki page, not on a document", said)

	def test_list_documents_by_value_and_by_what_is_missing(self):
		handbook = f"Flow Handbook `{self.document}`"
		self.set_values(self.department, ["Finance"])
		listed = self.ok("list_documents", {"project": self.project}, self.reader)
		self.assertIn(handbook, listed)
		self.assertIn(f"{self.department}: Finance", listed)
		self.assertIn(f"{self.campus}: Not set", listed)

		by_value = {"filter": self.department, "value": "Finance"}
		self.assertIn(handbook, self.ok("list_documents", by_value))
		self.assertEqual(self.ok("list_documents", {**by_value, "value": "Accounts"}), "No documents match.")
		self.assertIn(handbook, self.ok("list_documents", {"missing_filter": self.campus}))
		self.assertNotIn(handbook, self.ok("list_documents", {"missing_filter": self.department}))
		self.assertIn("missing_filter", self.error("list_documents", {"filter": self.department}))

	def test_project_defaults_reach_new_documents_only(self):
		args = {"project": self.project, "filter": self.department, "replace": ["Finance"]}
		said = self.ok("edit_project_defaults", args)
		self.assertIn("no value → Finance", said)
		self.assertIn("Existing documents stay the same.", said)
		self.assertEqual(self.held(self.project, self.department, PROJECT), ["Finance"])
		self.assertEqual(self.held(self.imp, self.department), [])
		self.assertRegex(
			self.ok("list_projects", {}, self.reader),
			rf"`{self.project}` \(\d+ documents\)\..*{self.department}: Finance",
		)

		refused = self.error("edit_project_defaults", {**args, "filter": self.campus, "replace": ["North"]})
		self.assertIn("not on a project", refused)

	def test_what_is_open_shows_its_values(self):
		self.set_values(self.department, ["Finance"])
		self.set_values(self.department, ["Accounts"], PROJECT)
		shown = describe_view(document=self.document)
		self.assertRegex(shown, rf"Filter values: .*{self.department}: Finance")
		self.assertRegex(shown, rf"Filter values: .*{self.campus}: Not set")
		self.assertRegex(shown, rf"Defaults for new documents: .*{self.department}: Accounts")

	def test_a_reader_changes_nothing_and_gets_no_card(self):
		calls = {
			"create_filter": {"label": "Nope"},
			"create_filter_values": {"filter": self.department, "values": ["Nope"]},
			"merge_filter_values": {"filter": self.department, "sources": ["Accounts"], "into": "Finance"},
			"delete_filter_value": {"filter": self.department, "value": "Accounts"},
			"edit_document_values": {
				"documents": [self.document],
				"filter": self.department,
				"add": ["Finance"],
			},
			"edit_project_defaults": {
				"project": self.project,
				"filter": self.department,
				"add": ["Finance"],
			},
		}
		for tool, args in calls.items():
			with self.subTest(tool):
				self.assertIn("Your role cannot", self.error(tool, args, self.reader))
		for tool in ("merge_filter_values", "delete_filter_value"):
			card = self.call(self.reader, tool, calls[tool], mode="confirm")
			self.assertEqual(card, {"requires_confirmation": False})
		self.assertEqual(self.labels(self.department), ["Accounts", "Finance"])
		self.assertEqual(self.held(self.imp, self.department), [])

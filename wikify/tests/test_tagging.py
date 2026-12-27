# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import json
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.share import add as share
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.api.wiki import get_space_tags, render_wiki_page
from wikify.engine import activity, llm, spend, store
from wikify.engine.loader.sectionizer import Section
from wikify.engine.loader.tagger import build_prompt, clean_batch, tag_sections
from wikify.engine.sectionize import _tag_sections
from wikify.engine.tagging import tag_document
from wikify.errors import KeyRejectedError
from wikify.tests._projects import make_project, make_user
from wikify.tests.test_categories import make_import
from wikify.tests.test_spend import use_test_spending


class TestTaggerPure(TestCase):
	def test_reuses_existing_tags_case_and_space_insensitively(self):
		raw = {"1": ["  hostel   rules ", "FEES"], "2": ["#admissions"]}
		result = clean_batch(raw, 2, ["Hostel Rules", "Fees", "Admissions"])
		self.assertEqual(result, [["Hostel Rules", "Fees"], ["Admissions"]])

	def test_drops_new_tags_when_an_existing_tag_already_classifies_the_section(self):
		raw = {"1": ["Hostel", "Late Night Curfew", "Extra New Tag"]}
		result = clean_batch(raw, 1, ["Hostel", "Exams"])
		self.assertEqual(result, [["Hostel"]])

	def test_creates_up_to_three_new_tags_when_unclassified_and_dedupes_in_batch(self):
		raw = {
			"1": ["Hostel"],
			"2": ["Library Access", "Book Borrowing", "Archival Policy", "Fourth Ignored"],
			"3": ["library  access"],
		}
		result = clean_batch(raw, 3, ["Hostel"])
		self.assertEqual(result[0], ["Hostel"])
		self.assertEqual(result[1], ["Library Access", "Book Borrowing", "Archival Policy"])
		self.assertEqual(result[2], ["Library Access"])

	def test_handles_claude_cli_stringified_json_and_retries_malformed(self):
		replies = iter(
			[
				"not json",
				json.dumps({"tags": json.dumps({"1": ["Hostel"]})}),
			]
		)
		result = tag_sections(
			[{"title": "Curfew", "hierarchy_path": "Hostel > Curfew", "markdown": "10 PM curfew."}],
			["Hostel"],
			call_model=lambda _prompt: next(replies),
		)
		self.assertEqual(result, [["Hostel"]])

	def test_retries_omitted_section_numbers_once(self):
		prompts: list[str] = []
		replies = iter(
			[
				json.dumps({"tags": {"1": ["Hostel"]}}),
				json.dumps({"tags": {"1": ["Library"]}}),
			]
		)

		def fake_call(prompt: str) -> str:
			prompts.append(prompt)
			return next(replies)

		result = tag_sections(
			[
				{"title": "Curfew", "hierarchy_path": "Curfew", "markdown": "10 PM."},
				{"title": "Books", "hierarchy_path": "Books", "markdown": "Borrow 5 books."},
			],
			["Hostel"],
			call_model=fake_call,
		)
		self.assertEqual(result, [["Hostel"], ["Library"]])
		self.assertEqual(len(prompts), 2)
		self.assertIn("TITLE: Books", prompts[1])
		self.assertNotIn("TITLE: Curfew", prompts[1])

	def test_prompt_encodes_existing_tags_with_commas_as_json(self):
		prompt = build_prompt([{"title": "Fees", "markdown": "Pay on time."}], ["Fees, Fines", "Hostel"])
		self.assertIn('["Fees, Fines", "Hostel"]', prompt)
		self.assertEqual(clean_batch({"1": ["fees, fines"]}, 1, ["Fees, Fines"]), [["Fees, Fines"]])

	def test_drops_numeric_and_empty_labels(self):
		raw = {"1": ["", "   ", "1.2", "# 3", "Campus Safety"]}
		result = clean_batch(raw, 1, [])
		self.assertEqual(result, [["Campus Safety"]])


class TestTagDocument(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Wikify Category", {"filter": categories.TAGS_FILTER})
		categories.seed_tags_filter()
		frappe.db.set_value("Wikify Filter", categories.TAGS_FILTER, "allow_multiple", 1)
		self.project = make_project()
		self.imp = make_import(self.project)
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Student Handbook"}).insert(
			ignore_permissions=True
		)
		frappe.db.set_value("Wikify Import", self.imp, "source_document", self.sd.name)
		store.replace_sections(
			self.sd.name,
			[
				Section(
					title="Campus Life",
					level=1,
					hierarchy_path=["Campus Life"],
					page_start=1,
					page_end=2,
					markdown="",
				),
				Section(
					title="Hostel Rules",
					level=2,
					hierarchy_path=["Campus Life", "Hostel Rules"],
					page_start=1,
					page_end=1,
					markdown="Quiet hours start at 10 PM.",
				),
				Section(
					title="Library Borrowing",
					level=2,
					hierarchy_path=["Campus Life", "Library Borrowing"],
					page_start=2,
					page_end=2,
					markdown="Students may borrow 5 books for 14 days.",
				),
			],
		)

	def test_tags_content_sections_reuses_existing_and_creates_when_unclassified(self):
		existing_hostel, _ = categories.ensure_value(categories.TAGS_FILTER, "Hostel")

		def fake_model(prompt: str) -> str:
			self.assertIn('"Hostel"', prompt)
			self.assertNotIn("TITLE: Campus Life\n", prompt)
			return json.dumps(
				{
					"tags": {
						"1": ["hostel", "Should Be Dropped"],
						"2": ["Library"],
					}
				}
			)

		result = tag_document(self.sd.name, call_model=fake_model)

		self.assertEqual(result["sections"], 2)
		self.assertEqual(result["tagged"], 2)
		self.assertEqual(result["untagged"], 0)
		self.assertEqual(result["created"], 1)
		self.assertEqual(result["failed_batches"], 0)
		self.assertEqual(result["by_tag"], {"Hostel": 1, "Library": 1})

		library = categories.find_value(categories.TAGS_FILTER, "Library")
		self.assertIsNotNone(library)
		sections = {
			row.title: row.name
			for row in frappe.get_all(
				"Source Section", filters={"source_document": self.sd.name}, fields=["name", "title"]
			)
		}
		self.assertEqual(
			categories.values_of(sections["Campus Life"], categories.TAGS_FILTER, categories.SECTION), []
		)
		self.assertEqual(
			categories.values_of(sections["Hostel Rules"], categories.TAGS_FILTER, categories.SECTION),
			[existing_hostel],
		)
		self.assertEqual(
			categories.values_of(sections["Library Borrowing"], categories.TAGS_FILTER, categories.SECTION),
			[library],
		)

	def test_single_value_tags_filter_does_not_create_unused_categories(self):
		frappe.db.set_value("Wikify Filter", categories.TAGS_FILTER, "allow_multiple", 0)
		self.addCleanup(frappe.db.set_value, "Wikify Filter", categories.TAGS_FILTER, "allow_multiple", 1)

		result = tag_document(
			self.sd.name,
			call_model=lambda _p: json.dumps(
				{"tags": {"1": ["Hostel", "Unused Extra"], "2": ["Library", "Unused Borrowing"]}}
			),
		)

		self.assertEqual(result["tagged"], 2)
		self.assertEqual(result["created"], 2)
		labels = set(
			frappe.get_all("Wikify Category", filters={"filter": categories.TAGS_FILTER}, pluck="label")
		)
		self.assertEqual(labels, {"Hostel", "Library"})

	def test_multi_batch_tagging_survives_a_failing_batch(self):
		many = [
			Section(
				title=f"Topic {i}",
				level=1,
				hierarchy_path=[f"Topic {i}"],
				page_start=i,
				page_end=i,
				markdown=f"Body for topic {i}.",
			)
			for i in range(1, 26)
		]
		store.replace_sections(self.sd.name, many)
		calls = {"count": 0}
		progress_calls: list[tuple[int, int]] = []

		def flaky_model(prompt: str) -> str:
			calls["count"] += 1
			if calls["count"] == 1:
				raise RuntimeError("transient provider outage")
			return json.dumps({"tags": {str(i): ["General Policy"] for i in range(1, 6)}})

		result = tag_document(
			self.sd.name,
			progress_cb=lambda done, total, _t, _l: progress_calls.append((done, total)),
			call_model=flaky_model,
		)

		self.assertEqual(result["sections"], 25)
		self.assertEqual(result["tagged"], 5)
		self.assertEqual(result["untagged"], 20)
		self.assertEqual(result["failed_batches"], 1)
		self.assertEqual(progress_calls, [(20, 25), (25, 25)])

	def test_a_spending_stop_ends_tagging_and_keeps_the_finished_batches(self):
		use_test_spending(self)

		def one_dollar_call(model, _messages, label="", **_kwargs):
			llm.record_metrics(label, model, 0, {"cost": 1})
			return {"choices": [{"message": {"content": json.dumps({"tags": {"1": ["Hostel"]}})}}]}

		with (
			patch("wikify.engine.tagging.BATCH_SIZE", 1),
			patch("wikify.engine.settings.openrouter_key", return_value="test-key"),
			patch("wikify.engine.llm.chat_completion", side_effect=one_dollar_call) as chat,
			self.change_settings("Wikify Settings", daily_spend_limit=1),
			self.assertRaisesRegex(spend.SpendingStoppedError, r"spending limit of \$1"),
		):
			_tag_sections(self.sd.name, 2, None, "", None)
		self.assertEqual(chat.call_count, 1)
		names = [section["name"] for section in store.get_sections_to_tag(self.sd.name)]
		self.assertEqual(len(store.get_tagged_section_names(names, categories.TAGS_FILTER)), 1)

	def test_a_rejected_key_ends_tagging(self):
		with (
			patch("wikify.engine.tagging.BATCH_SIZE", 1),
			patch("wikify.engine.settings.openrouter_key", return_value="test-key"),
			patch("wikify.engine.llm.chat_completion", side_effect=KeyRejectedError("rejected")) as chat,
			self.assertRaises(KeyRejectedError),
		):
			_tag_sections(self.sd.name, 2, None, "", None)
		self.assertEqual(chat.call_count, 1)

	def test_rebuild_sections_tag_helper_logs_success_and_error(self):
		events: list[tuple[str, dict]] = []
		stages: list[str] = []

		def fake_tag_document(_sd, progress_cb=None, project_context=""):
			if progress_cb:
				progress_cb(2, 2, "Hostel Rules", ["Hostel"])
			return {"sections": 2, "tagged": 2, "untagged": 0, "created": 1, "by_tag": {"Hostel": 2}}

		with patch("wikify.engine.sectionize.tag_document", side_effect=fake_tag_document):
			_tag_sections(self.sd.name, 2, stages.append, "", lambda ev, meta: events.append((ev, meta)))
		self.assertEqual([ev for ev, _ in events], ["tags.start", "tags.progress", "tags.done"])
		self.assertEqual(events[1][1], {"done": 2, "total": 2})
		self.assertIn("Tagging sections", stages)
		self.assertIn("Tagging sections (2/2)", stages)

		err_events: list[tuple[str, dict]] = []
		with patch("wikify.engine.sectionize.tag_document", side_effect=RuntimeError("boom")):
			_tag_sections(self.sd.name, 2, None, "", lambda ev, meta: err_events.append((ev, meta)))
		self.assertEqual([ev for ev, _ in err_events], ["tags.start", "tags.error"])
		self.assertIn("Unexpected error (RuntimeError)", err_events[1][1]["error"])

	def test_replace_sections_clears_old_section_tag_links(self):
		tag, _ = categories.ensure_value(categories.TAGS_FILTER, "Hostel")
		old_section = frappe.db.get_value(
			"Source Section", {"source_document": self.sd.name, "title": "Hostel Rules"}, "name"
		)
		categories.set_values(old_section, categories.TAGS_FILTER, [tag], categories.SECTION)

		store.replace_sections(
			self.sd.name,
			[
				Section(
					title="Updated Section",
					level=1,
					hierarchy_path=["Updated Section"],
					page_start=1,
					page_end=1,
					markdown="Fresh content.",
				)
			],
		)
		self.assertEqual(
			frappe.db.count(
				"Wikify Category Link", {"parenttype": categories.SECTION, "parent": old_section}
			),
			0,
		)

	def test_render_wiki_page_hides_group_editor_and_enforces_acl(self):
		tag, _ = categories.ensure_value(categories.TAGS_FILTER, "Hostel")
		section = frappe.db.get_value(
			"Source Section", {"source_document": self.sd.name, "title": "Hostel Rules"}, "name"
		)
		group_section = frappe.db.get_value(
			"Source Section", {"source_document": self.sd.name, "title": "Campus Life"}, "name"
		)
		categories.set_values(section, categories.TAGS_FILTER, [tag], categories.SECTION)

		space_tag = frappe.generate_hash(length=6)
		space = frappe.get_doc(
			{"doctype": "Wiki Space", "space_name": f"TagSpace {space_tag}", "route": f"tag-{space_tag}"}
		).insert(ignore_permissions=True)
		group_doc = frappe.get_doc(
			{
				"doctype": "Wiki Document",
				"title": "Campus Life",
				"wiki_space": space.name,
				"parent_wiki_document": space.root_group,
				"is_group": 1,
				"content": "",
			}
		).insert(ignore_permissions=True)
		wiki_doc = frappe.get_doc(
			{
				"doctype": "Wiki Document",
				"title": "Hostel Rules",
				"wiki_space": space.name,
				"parent_wiki_document": group_doc.name,
				"is_group": 0,
				"content": "Quiet hours start at 10 PM.",
			}
		).insert(ignore_permissions=True)
		store.set_section_wiki_document(group_section, group_doc.name)
		store.set_section_wiki_document(section, wiki_doc.name)
		frappe.db.set_value("Source Document", self.sd.name, "wiki_space", space.name)

		# Leaf page returns editable section + tags; group container returns no tag editor.
		rendered = render_wiki_page(wiki_doc.name)
		self.assertEqual(rendered["section"], section)
		self.assertEqual(rendered["tags"], {categories.TAGS_FILTER: [tag]})
		self.assertTrue(rendered["can_write"])

		group_rendered = render_wiki_page(group_doc.name)
		self.assertIsNone(group_rendered["section"])
		self.assertEqual(group_rendered["tags"], {})
		self.assertFalse(group_rendered["can_write"])

		self.assertEqual(
			get_space_tags(space.name),
			{wiki_doc.name: [{"name": tag, "label": "Hostel", "filter": categories.TAGS_FILTER}]},
		)

		# A reader with read-only access gets can_write=False; a user without Wiki Space read is denied.
		reader = make_user("wiki-tag-reader@example.com")
		outsider = make_user("wiki-tag-outsider@example.com")
		share("Wikify Project", self.project, reader, read=1)
		share("Wikify Import", self.imp, reader, read=1)
		share("Wiki Space", space.name, reader, read=1)
		share("Wiki Document", wiki_doc.name, reader, read=1)
		self.addCleanup(frappe.set_user, "Administrator")

		frappe.set_user(reader)
		reader_page = render_wiki_page(wiki_doc.name)
		self.assertFalse(reader_page["can_write"])
		self.assertEqual(reader_page["tags"], {categories.TAGS_FILTER: [tag]})

		frappe.set_user(outsider)
		with self.assertRaises(frappe.PermissionError):
			get_space_tags(space.name)

	def test_activity_timeline_shows_tags_step_with_summary_and_detail(self):
		now = datetime(2026, 12, 18, 12, 0, 0)
		entries = [
			{
				"idx_seq": 0,
				"creation": now,
				"owner": "Administrator",
				"stage": "parse",
				"level": "info",
				"message": "Start",
				"details": json.dumps({"event": "parse.start", "run": "r1"}),
			},
			{
				"idx_seq": 1,
				"creation": now,
				"owner": "Administrator",
				"stage": "parse",
				"level": "info",
				"message": "Sections",
				"details": json.dumps({"event": "sections.done", "run": "r1", "sections": 3, "top_level": 1}),
			},
			{
				"idx_seq": 2,
				"creation": now,
				"owner": "Administrator",
				"stage": "tag",
				"level": "info",
				"message": "Tagging",
				"details": json.dumps({"event": "tags.start", "run": "r1", "sections": 3}),
			},
			{
				"idx_seq": 3,
				"creation": now,
				"owner": "Administrator",
				"stage": "tag",
				"level": "info",
				"message": "Tagged",
				"details": json.dumps(
					{
						"event": "tags.done",
						"run": "r1",
						"sections": 3,
						"tagged": 2,
						"created": 1,
						"by_tag": {"Hostel": 2, "Library": 1},
					}
				),
			},
			{
				"idx_seq": 4,
				"creation": now,
				"owner": "Administrator",
				"stage": "generate",
				"level": "info",
				"message": "Built",
				"details": json.dumps({"event": "build.done", "run": "r1", "pages": 2, "groups": 1}),
			},
		]
		runs = activity.fold(entries, activity.Context(user="Administrator", now=now, status="In Review"))
		steps = runs[0]["steps"]
		self.assertEqual(
			[step["id"] for step in steps], ["r1-read", "r1-improve", "r1-sections", "r1-tags", "r1-build"]
		)
		tags_step = steps[3]
		self.assertEqual(tags_step["icon"], "tags")
		self.assertEqual(tags_step["status"], "done")
		self.assertEqual(tags_step["title"], "Tagged 2 sections")
		self.assertEqual(tags_step["summary"], "2 tags · 1 new")
		self.assertEqual(
			tags_step["detail"],
			{
				"type": "tags",
				"created": 1,
				"tags": [{"label": "Hostel", "count": 2}, {"label": "Library", "count": 1}],
			},
		)

		# Running state shows Tagging sections before tags.done arrives.
		running = activity.fold(
			entries[:3], activity.Context(user="Administrator", now=now, status="Processing")
		)
		self.assertEqual(running[0]["steps"][3]["status"], "running")
		self.assertEqual(running[0]["steps"][3]["title"], "Tagging sections")

		# Error state renders as a non-fatal warning while build still succeeds.
		err_entries = [
			*entries[:3],
			{
				"idx_seq": 3,
				"creation": now,
				"owner": "Administrator",
				"stage": "tag",
				"level": "warn",
				"message": "Tagging failed",
				"details": json.dumps({"event": "tags.error", "run": "r1", "error": "Provider timeout"}),
			},
			entries[4],
		]
		warned = activity.fold(
			err_entries, activity.Context(user="Administrator", now=now, status="In Review")
		)
		self.assertEqual(warned[0]["steps"][3]["status"], "warn")
		self.assertEqual(warned[0]["steps"][3]["title"], "Could not tag sections")
		self.assertEqual(warned[0]["steps"][3]["note"], "Provider timeout")
		self.assertEqual(warned[0]["steps"][4]["status"], "done")

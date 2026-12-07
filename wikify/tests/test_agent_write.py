# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from wikify.agent import session
from wikify.agent.context import Ctx
from wikify.agent.loop import AgentRunner
from wikify.agent.tools import taxonomy as tax
from wikify.engine import store
from wikify.engine.loader.sectionizer import Section
from wikify.tests import _cleanup


def _sec(title, level, path, p_start, p_end):
	return Section(
		title=title,
		level=level,
		hierarchy_path=path,
		page_start=p_start,
		page_end=p_end,
		markdown=f"body of {title}",
	)


def _text_chunk(text):
	return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=None))])


def _tool_chunk(index, call_id, name, arguments):
	tc = SimpleNamespace(index=index, id=call_id, function=SimpleNamespace(name=name, arguments=arguments))
	return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=[tc]))])


class FakeLLM:
	def __init__(self, streams):
		self.streams = list(streams)
		self.calls = []

	def __call__(self, model, messages, tools, *, stream=True):
		self.calls.append({"model": model, "messages": list(messages)})
		return iter(self.streams.pop(0))


class TestAgentWrite(FrappeTestCase):
	def setUp(self):
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Write Test"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(_cleanup.delete_document, self.sd.name)
		_cleanup.register_session_sweep(self)
		store.replace_sections(
			self.sd.name,
			[
				_sec("1. Alpha", 1, ["1. Alpha"], 1, 2),
				_sec("1.1 Alpha-One", 2, ["1. Alpha", "1.1 Alpha-One"], 1, 1),
				_sec("2. Beta", 1, ["2. Beta"], 3, 3),
			],
		)
		self.ctx = Ctx(session="x", user="Administrator", source_document=self.sd.name)

	def _sections(self):
		return frappe.get_all("Source Section", filters={"source_document": self.sd.name}, order_by="lft asc")

	def test_create_section_type_slugifies_and_is_idempotent(self):
		r1 = tax._create_section_type(self.ctx, {"type_name": "Surgical Procedures"})
		self.assertIn("surgical_procedures", r1)
		self.assertTrue(frappe.db.exists("Section Type", "surgical_procedures"))
		r2 = tax._create_section_type(self.ctx, {"type_name": "surgical procedures"})
		self.assertIn("already exists", r2)

	def add_tagged_types(self):
		for type_name in ("zz_merge_source", "zz_merge_target"):
			tax.sections.create_section_type(type_name, label=type_name.replace("_", " ").title())
			self.addCleanup(_cleanup.delete_section_type, type_name)
		source_sections = self._sections()
		for section, type_name in zip(
			source_sections, ("zz_merge_source", "zz_merge_source", "zz_merge_target"), strict=True
		):
			frappe.db.set_value("Source Section", section.name, "section_type", type_name)
		return source_sections

	def get_section_types(self, source_sections):
		return [
			frappe.db.get_value("Source Section", section.name, "section_type") for section in source_sections
		]

	def test_rename_section_type_keeps_its_sections(self):
		source_sections = self.add_tagged_types()
		result = tax.rename_section_type(
			self.ctx, {"type_name": "zz_merge_source", "new_label": "Zz Renamed Source"}
		)
		self.assertIn("Zz Renamed Source", result)
		self.assertEqual(frappe.db.get_value("Section Type", "zz_merge_source", "label"), "Zz Renamed Source")
		self.assertEqual(
			self.get_section_types(source_sections), ["zz_merge_source", "zz_merge_source", "zz_merge_target"]
		)

	def test_merge_section_types_moves_sections_and_deletes_source(self):
		source_sections = self.add_tagged_types()
		result = tax.merge_section_types(self.ctx, {"source": "zz_merge_source", "target": "zz_merge_target"})
		self.assertIn("Moved 2 section(s)", result)
		self.assertFalse(frappe.db.exists("Section Type", "zz_merge_source"))
		self.assertEqual(self.get_section_types(source_sections), ["zz_merge_target"] * 3)

	def test_merge_section_types_refuses_itself_unknown_and_catch_all_types(self):
		source_sections = self.add_tagged_types()
		same = tax.merge_section_types(self.ctx, {"source": "zz_merge_source", "target": "zz_merge_source"})
		self.assertIn("two different", same)
		unknown = tax.merge_section_types(self.ctx, {"source": "zz_merge_source", "target": "zz_nope"})
		self.assertIn("Unknown Section Type zz_nope", unknown)
		catch_all = tax.merge_section_types(self.ctx, {"source": "other", "target": "zz_merge_target"})
		self.assertIn("catch-all", catch_all)
		self.assertTrue(frappe.db.exists("Section Type", "zz_merge_source"))
		self.assertTrue(frappe.db.exists("Section Type", "other"))
		self.assertEqual(
			self.get_section_types(source_sections), ["zz_merge_source", "zz_merge_source", "zz_merge_target"]
		)

	def test_section_type_edits_need_permission(self):
		source_sections = self.add_tagged_types()
		desk_user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"desk-{frappe.generate_hash(length=6)}@example.com",
				"first_name": "Desk",
				"roles": [{"role": "Desk User"}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "User", desk_user.name, force=True)
		frappe.set_user(desk_user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		merged = tax.merge_section_types(self.ctx, {"source": "zz_merge_source", "target": "zz_merge_target"})
		renamed = tax.rename_section_type(self.ctx, {"type_name": "zz_merge_source", "new_label": "Zz Desk"})
		frappe.set_user("Administrator")
		self.assertIn("Couldn't merge", merged)
		self.assertIn("Couldn't rename", renamed)
		self.assertEqual(frappe.db.get_value("Section Type", "zz_merge_source", "label"), "Zz Merge Source")
		self.assertEqual(
			self.get_section_types(source_sections), ["zz_merge_source", "zz_merge_source", "zz_merge_target"]
		)

	def test_merge_section_types_waits_for_confirmation(self):
		source_sections = self.add_tagged_types()
		arguments = '{"source": "zz_merge_source", "target": "zz_merge_target"}'
		held_session = self._make_session()
		held_llm = FakeLLM(
			[
				[_tool_chunk(0, "c1", "merge_section_types", arguments)],
				[_text_chunk("Confirm the merge?")],
			]
		)
		events = []
		with (
			patch("wikify.agent.llm.complete_with_tools", held_llm),
			patch(
				"frappe.publish_realtime",
				lambda event, payload=None, *a, **k: events.append((event, payload)),
			),
		):
			AgentRunner(held_session.name, "Administrator").run()
		confirm = next(payload for event, payload in events if event.startswith("wikify_agent_confirm"))
		self.assertEqual(
			confirm["summary"],
			"Move 2 section(s) from Section Type 'zz_merge_source' to 'zz_merge_target', "
			"then delete 'zz_merge_source'.",
		)
		self.assertTrue(frappe.db.exists("Section Type", "zz_merge_source"))

		approved_session = self._make_session()
		approved_llm = FakeLLM(
			[
				[_tool_chunk(0, "c2", "merge_section_types", arguments)],
				[_text_chunk("Merged.")],
			]
		)
		with patch("wikify.agent.llm.complete_with_tools", approved_llm):
			AgentRunner(approved_session.name, "Administrator", approved_tools=["merge_section_types"]).run()
		self.assertFalse(frappe.db.exists("Section Type", "zz_merge_source"))
		self.assertEqual(self.get_section_types(source_sections), ["zz_merge_target"] * 3)

	def _make_session(self):
		sess = session.get_or_create(
			None, user="Administrator", scope="document", source_document=self.sd.name
		)
		session.append_message(sess.name, "user", "Re-parse the whole document.", status="done")
		session.set_running(sess.name, True)
		return sess

	def test_ask_clarification_ends_turn(self):
		sess = self._make_session()
		fake = FakeLLM(
			[
				[
					_tool_chunk(
						0, "c1", "ask_clarification", '{"question": "Which page?", "options": ["1", "2"]}'
					)
				]
			]
		)
		events = []
		with (
			patch("wikify.agent.llm.complete_with_tools", fake),
			patch("frappe.publish_realtime", lambda event, *a, **k: events.append(event)),
		):
			AgentRunner(sess.name, "Administrator").run()
		self.assertTrue(any(e.startswith("wikify_agent_clarify") for e in events))
		clar = frappe.get_all(
			"Wikify Agent Message",
			filters={"session": sess.name, "role": "assistant", "status": "clarification"},
			fields=["content"],
		)
		self.assertEqual(len(clar), 1)
		self.assertIn("Which page?", clar[0].content)
		self.assertEqual(len(fake.calls), 1)

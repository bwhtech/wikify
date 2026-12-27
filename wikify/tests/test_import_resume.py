# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify import categories, source_pdf
from wikify.api import imports as imports_api
from wikify.api.activity import get_activity
from wikify.engine import llm, parse_pdf, remediate_pdf, spend, store
from wikify.engine.parsers import pymupdf as baseline
from wikify.errors import KeyRejectedError
from wikify.jobs import parse as parse_job
from wikify.tests import _cleanup
from wikify.tests._projects import make_project
from wikify.tests.test_parse_pipeline import _make_sample_pdf
from wikify.tests.test_remediate_pipeline import _MERMAID, _fake_chat
from wikify.tests.test_spend import use_test_spending


class TestImportResume(IntegrationTestCase):
	def setUp(self):
		commit = patch("frappe.db.commit")
		commit.start()
		self.addCleanup(commit.stop)
		rollback = patch("frappe.db.rollback")
		rollback.start()
		self.addCleanup(rollback.stop)
		realtime = patch.object(frappe, "publish_realtime")
		realtime.start()
		self.addCleanup(realtime.stop)
		self.addCleanup(frappe.flags.pop, "wikify_run", None)

		from wikify.engine import settings as engine_settings

		real_get = engine_settings.get
		# One worker reads the pages in order, so a run stopped after one page always stops after page 1.
		pinned = {"judge_all_pages": 0, "remediation_workers": 1}
		settings_patch = patch(
			"wikify.engine.settings.get",
			side_effect=lambda field: pinned[field] if field in pinned else real_get(field),
		)
		settings_patch.start()
		self.addCleanup(settings_patch.stop)

		self.project = make_project("Resume Test")
		self.addCleanup(_cleanup.delete_project, self.project)
		self._spaces: list[str] = []
		self.addCleanup(self._cleanup_spaces)

	def _cleanup_spaces(self):
		for space in self._spaces:
			if frappe.db.exists("Wiki Space", space):
				_cleanup.delete_wiki_space(space)

	def _make_import(self, title: str = "Resume Doc") -> str:
		tmp_dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, tmp_dir, True)
		pdf_file = Path(tmp_dir) / "sample.pdf"
		_make_sample_pdf(str(pdf_file))
		uploaded = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{frappe.generate_hash(length=6)}-sample.pdf",
				"content": pdf_file.read_bytes(),
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": title,
				"project": self.project,
				"pdf": uploaded.file_url,
				"status": "Processing",
			}
		).insert(ignore_permissions=True)
		return imp.name

	def _track_space(self, import_name: str) -> None:
		space = frappe.db.get_value("Wikify Import", import_name, "wiki_space")
		if space:
			self._spaces.append(space)
		sd = frappe.db.get_value("Wikify Import", import_name, "source_document")
		sd_space = sd and frappe.db.get_value("Source Document", sd, "wiki_space")
		if sd_space and sd_space not in self._spaces:
			self._spaces.append(sd_space)

	def _events(self, import_name: str) -> list[str]:
		rows = frappe.get_all(
			"Import Log Entry",
			filters={"import": import_name},
			pluck="details",
			order_by="creation asc, idx_seq asc",
		)
		return [json.loads(raw).get("event") for raw in rows if raw]

	def test_resume_mid_stage_1_reuses_parsed_pages_and_cleans_incomplete_page(self):
		imp_name = self._make_import("Resume Stage 1")
		real_parse_page = baseline.parse_page

		def fail_on_page_2(path, page_no, page_text):
			if page_no == 2:
				raise RuntimeError("worker killed on page 2")
			return real_parse_page(path, page_no, page_text)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			patch("wikify.engine.parsers.pymupdf.parse_page", side_effect=fail_on_page_2),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		sd = frappe.db.get_value("Wikify Import", imp_name, "source_document")
		self.assertTrue(sd)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Failed")
		page1_before = frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 1}, "name")
		self.assertTrue(page1_before)

		incomplete_p2 = store.add_page(sd, 2, "text", b"png", "partial")
		self.assertTrue(frappe.db.exists("Source Page", incomplete_p2))

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		parsed_pages: list[int] = []

		def track_parse_page(path, page_no, page_text):
			parsed_pages.append(page_no)
			return real_parse_page(path, page_no, page_text)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			patch("wikify.engine.parsers.pymupdf.parse_page", side_effect=track_parse_page),
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		self.assertEqual(parsed_pages, [2, 3])
		self.assertFalse(frappe.db.exists("Source Page", incomplete_p2))
		self.assertEqual(
			frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 1}, "name"),
			page1_before,
		)
		self.assertEqual(frappe.db.count("Source Page", {"source_document": sd}), 3)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def test_resume_mid_stage_2_skips_stage_1_and_already_improved_pages(self):
		imp_name = self._make_import("Resume Stage 2")

		def fail_after_page_1(done, total):
			if done == 1:
				raise RuntimeError("worker stopped after page 1")

		real_remediate = remediate_pdf

		def partial_remediate(*args, **kwargs):
			original_progress = kwargs.get("progress_cb")

			def wrapped_progress(done, total):
				if original_progress:
					original_progress(done, total)
				fail_after_page_1(done, total)

			kwargs["progress_cb"] = wrapped_progress
			return real_remediate(*args, **kwargs)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
			patch("wikify.jobs.parse.remediate_pdf", side_effect=partial_remediate),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		sd = frappe.db.get_value("Wikify Import", imp_name, "source_document")
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Failed")
		p1 = frappe.db.get_value(
			"Source Page",
			{"source_document": sd, "page_no": 1},
			["remediation_method", "canonical_source"],
			as_dict=True,
		)
		p2_method = frappe.db.get_value(
			"Source Page", {"source_document": sd, "page_no": 2}, "remediation_method"
		)
		self.assertEqual((p1.remediation_method, p1.canonical_source), ("cleanup", "cleanup"))
		self.assertFalse(p2_method)

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md) as clean_mock,
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID) as vlm_mock,
			patch("wikify.jobs.parse.parse_pdf") as parse_mock,
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		parse_mock.assert_not_called()
		self.assertEqual(vlm_mock.call_count, 2)
		self.assertEqual(clean_mock.call_count, 1)
		self.assertIn("parse.cached", self._events(imp_name))
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")
		self.assertEqual(
			frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 3}, "canonical_source"),
			"vlm",
		)

	def test_an_import_stops_between_pages_at_the_spending_limit_and_retry_continues_it(self):
		use_test_spending(self)
		imp_name = self._make_import("Limited")

		def one_dollar_call(model, messages, label="", **kwargs):
			llm.record_metrics(label, model, 0, {"cost": 1})
			return _fake_chat(model, messages, label, **kwargs)

		def page_methods():
			filters = {"source_document": frappe.db.get_value("Wikify Import", imp_name, "source_document")}
			return frappe.get_all("Source Page", filters, pluck="remediation_method", order_by="page_no")

		with (
			patch("wikify.engine.settings.openrouter_key", return_value="test-key"),
			patch("wikify.engine.llm.chat_completion", side_effect=one_dollar_call),
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			# The judge of page 3 costs $1. Page 1 then costs $2, and page 2 can start before that.
			with self.change_settings("Wikify Settings", daily_spend_limit=2):
				parse_job.run(imp_name)
				status, error, document = frappe.db.get_value(
					"Wikify Import", imp_name, ["status", "error", "source_document"]
				)
				self.assertEqual(status, "Failed")
				self.assertTrue(error.startswith("Wikify reached its AI spending limit of $2"), error)
				self.assertTrue(page_methods()[0])
				self.assertFalse(page_methods()[2])
				self.assertEqual(
					frappe.db.get_value("Source Document", document, "llm_cost"), spend.spent_today()
				)

			imports_api.retry(imp_name)
			parse_job.run(imp_name)

		self._track_space(imp_name)
		self.assertTrue(all(page_methods()))
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def _page_states(self, import_name: str) -> list[tuple]:
		document = frappe.db.get_value("Wikify Import", import_name, "source_document")
		fields = ["remediation_method", "canonical_source", "llm_cost"]
		rows = frappe.get_all("Source Page", {"source_document": document}, fields, order_by="page_no")
		return [tuple(row.values()) for row in rows]

	def _run_with_answers(self, import_name: str, rejects) -> list[str]:
		"""Run the job. The key is rejected from the first call that `rejects(label, calls)` picks."""
		calls: list[str] = []
		rejected = []

		def answer(model, messages, label="", **kwargs):
			calls.append(label)
			if rejected or rejects(label, calls):
				rejected.append(label)
				raise KeyRejectedError("The AI service rejected the OpenRouter key.")
			llm.record_metrics(label, model, 0, {"cost": 1})
			reply = _fake_chat(model, messages, label, **kwargs)
			if label != "judge":
				reply["choices"][0]["message"]["content"] = _MERMAID
			return reply

		with (
			patch("wikify.engine.settings.openrouter_key", return_value="test-key"),
			patch("wikify.engine.llm.chat_completion", side_effect=answer),
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			if frappe.db.get_value("Wikify Import", import_name, "status") == "Failed":
				imports_api.retry(import_name)
			parse_job.run(import_name)
		self._track_space(import_name)
		return calls

	def _stopped_step(self, import_name: str) -> dict:
		with patch("wikify.api.activity.readable_chats", return_value=set()):
			steps = get_activity(import_name)["runs"][-1]["steps"]
		[stopped] = [step for step in steps if step["status"] == "error"]
		return stopped

	def test_a_rejected_key_stops_the_import_and_retry_reads_the_pages(self):
		use_test_spending(self)
		imp_name = self._make_import("Rejected key")
		calls = self._run_with_answers(imp_name, lambda label, _calls: label != "judge")
		# One worker has at most two pages in flight, and a rejected page is not sent again for cleanup.
		self.assertLessEqual(len(calls) - calls.count("judge"), 2)
		status, error = frappe.db.get_value("Wikify Import", imp_name, ["status", "error"])
		self.assertEqual(status, "Failed")
		self.assertIn("rejected the OpenRouter key", error)
		self.assertEqual([state[:2] for state in self._page_states(imp_name)], [("", "baseline")] * 3)

		lines = frappe.get_all("Import Log Entry", {"import": imp_name}, ["level", "message"])
		[line] = [line.message for line in lines if line.level == "error"]
		self.assertIn("rejected the OpenRouter key", line)
		stopped = self._stopped_step(imp_name)
		self.assertEqual(stopped["title"], "Could not improve the pages")
		self.assertIn("rejected the OpenRouter key", stopped["error"])
		self.assertTrue(stopped["retry"])

		self._run_with_answers(imp_name, lambda _label, _calls: False)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")
		self.assertTrue(all(method for method, _source, _cost in self._page_states(imp_name)))

	def test_a_page_paid_for_before_the_key_is_rejected_is_not_paid_for_again(self):
		for rejected_label in ("vlm_parse", "cleanup", "judge"):
			with self.subTest(rejected_label):
				use_test_spending(self)
				imp_name = self._make_import(f"Rejected at {rejected_label}")
				# The judge of the parse, then a paid read of page 1. The next call of this kind is rejected.
				self._run_with_answers(
					imp_name,
					lambda label, calls: label == rejected_label
					and calls.count("vlm_parse") > (rejected_label == "vlm_parse"),
				)
				self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Failed")
				self.assertEqual(self._stopped_step(imp_name)["title"], "Could not improve the pages")
				paid = [state for state in self._page_states(imp_name) if state[0]]
				self.assertTrue(paid)

				retried = self._run_with_answers(imp_name, lambda _label, _calls: False)
				self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")
				self.assertEqual(retried.count("vlm_parse"), 3 - len(paid))
				# Page 3 needs the judge, so its paid read is only adopted once the key works again.
				self.assertEqual(self._page_states(imp_name)[2][:2], ("vlm", "vlm"))

	def test_a_key_rejected_while_the_pages_are_read_stops_there_and_retry_judges_the_page(self):
		use_test_spending(self)
		imp_name = self._make_import("Rejected judge")
		self.assertEqual(self._run_with_answers(imp_name, lambda *_args: True), ["judge"])
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Failed")
		calls = self._run_with_answers(imp_name, lambda _label, _calls: False)
		self.assertEqual(calls[0], "judge")
		self.assertEqual(len(self._page_states(imp_name)), 3)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def test_the_job_refuses_a_pdf_over_a_limit_with_a_plain_message(self):
		for limit, message in (
			(
				self.change_settings("Wikify Settings", max_pdf_pages=2),
				"has 3 pages. The limit is 2 pages per PDF.",
			),
			(patch.object(source_pdf, "MAX_PAGE_AREA", 1000), "Page 1 of "),
		):
			imp_name = self._make_import("Over a limit")
			with self.subTest(message), limit, patch.object(frappe, "publish_realtime") as publish:
				parse_job.run(imp_name)
				progress = [call.args[1] for call in publish.call_args_list if "progress" in call.args[0]]
				self.assertEqual(progress[-1]["status"], "Failed")
				status, error = frappe.db.get_value("Wikify Import", imp_name, ["status", "error"])
				self.assertEqual(status, "Failed")
				self.assertIn(message, error)
				self.assertNotIn("Traceback", error)

	def test_resume_stage_2_recovers_pre_fix_adopted_page_without_canonical_update(self):
		imp_name = self._make_import("Pre-fix Crash")
		pdf_url = frappe.db.get_value("Wikify Import", imp_name, "pdf")
		pdf_path = frappe.get_doc("File", {"file_url": pdf_url}).get_full_path()
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
		):
			sd = parse_pdf(
				pdf_path, title="Pre-fix Crash", import_name=imp_name, pdf_url=pdf_url, sectionize=False
			)
		frappe.db.set_value("Wikify Import", imp_name, {"source_document": sd, "status": "Failed"})

		for page in store.get_pages(sd):
			frappe.db.set_value(
				"Source Page",
				page["name"],
				{"canonical_source": "", "canonical_markdown": "", "canonical_composite": 0.0},
			)
		p1 = frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 1}, "name")
		frappe.db.set_value(
			"Source Page",
			p1,
			{
				"remediation_method": "cleanup",
				"remediation_adopted": 1,
				"remediation_markdown": "# Recovered Clean Page 1\n\nContent from earlier run.",
				"remediation_composite": 0.99,
			},
		)

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID) as vlm_mock,
			patch("wikify.jobs.parse.parse_pdf") as parse_mock,
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		parse_mock.assert_not_called()
		self.assertEqual(vlm_mock.call_count, 2)
		recovered = frappe.db.get_value(
			"Source Page", p1, ["canonical_source", "canonical_markdown", "canonical_composite"], as_dict=True
		)
		self.assertEqual(recovered.canonical_source, "cleanup")
		self.assertIn("Recovered Clean Page 1", recovered.canonical_markdown)
		self.assertEqual(recovered.canonical_composite, 0.99)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def test_resume_at_stage_3_skips_read_and_improve(self):
		imp_name = self._make_import("Resume Stage 3")

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
			patch("wikify.jobs.parse.sectionize_document", side_effect=RuntimeError("sectionize boom")),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Failed")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.vlm.parse_page_image") as vlm_mock,
			patch("wikify.jobs.parse.parse_pdf") as parse_mock,
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		parse_mock.assert_not_called()
		vlm_mock.assert_not_called()
		events = self._events(imp_name)
		self.assertIn("parse.cached", events)
		self.assertIn("remediate.cached", events)
		self.assertIn("sections.done", events)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def test_resume_mid_stage_4_skips_earlier_stages_and_already_tagged_sections(self):
		categories.seed_tags_filter()
		tag_filter = categories.page_tag_filter()
		tag_id, _ = categories.ensure_value(tag_filter, f"ResumeTag-{frappe.generate_hash(length=6)}")

		imp_name = self._make_import("Resume Stage 4")

		def fail_tagging(source_document, *args, **kwargs):
			sections = store.get_sections_to_tag(source_document)
			self.assertGreaterEqual(len(sections), 2)
			categories.set_values(sections[0]["name"], tag_filter, [tag_id], categories.SECTION)
			raise RuntimeError("worker killed mid-tagging")

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, **kw: (
					f"## Chapter 1\n\n{md}" if "Introduction" in md else f"## Chapter 2\n\n{md}"
				),
			),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
			patch.object(parse_job._ImportRunner, "_should_tag_sections", return_value=True),
			patch("wikify.jobs.parse.tag_document_sections", side_effect=fail_tagging),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		sd = frappe.db.get_value("Wikify Import", imp_name, "source_document")
		sections = store.get_sections_to_tag(sd)
		already_tagged_name = sections[0]["name"]
		remaining_names = [s["name"] for s in sections[1:]]

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		seen_batch_names: list[str] = []

		def fake_tag_sections(batch, existing_tags, **kwargs):
			seen_batch_names.extend(s["name"] for s in batch)
			return [["General"] for _ in batch]

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.jobs.parse.parse_pdf") as parse_mock,
			patch("wikify.jobs.parse.remediate_pdf") as rem_mock,
			patch("wikify.jobs.parse.sectionize_document") as sec_mock,
			patch.object(parse_job._ImportRunner, "_should_tag_sections", return_value=True),
			patch("wikify.engine.tagging.tag_sections", side_effect=fake_tag_sections),
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		parse_mock.assert_not_called()
		rem_mock.assert_not_called()
		sec_mock.assert_not_called()
		self.assertEqual(seen_batch_names, remaining_names)
		self.assertNotIn(already_tagged_name, seen_batch_names)
		events = self._events(imp_name)
		self.assertIn("sections.cached", events)
		self.assertIn("tags.done", events)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def test_resume_at_stage_5_skips_stages_1_to_4_and_reuses_partial_wiki_space(self):
		categories.seed_tags_filter()
		imp_name = self._make_import("Resume Stage 5")

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
			patch.object(parse_job._ImportRunner, "_should_tag_sections", return_value=True),
			patch(
				"wikify.engine.tagging.tag_sections",
				side_effect=lambda batch, *a, **kw: [["Topic"] for _ in batch],
			),
			patch(
				"wikify.engine.generate._WikiGenerator._build_structure",
				side_effect=RuntimeError("wiki boom"),
			),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		sd = frappe.db.get_value("Wikify Import", imp_name, "source_document")
		partial_space = frappe.db.get_value("Source Document", sd, "wiki_space")
		self.assertTrue(partial_space)
		self.assertFalse(frappe.db.get_value("Wikify Import", imp_name, "wiki_space"))
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Failed")

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.jobs.parse.parse_pdf") as parse_mock,
			patch("wikify.jobs.parse.remediate_pdf") as rem_mock,
			patch("wikify.jobs.parse.sectionize_document") as sec_mock,
			patch("wikify.jobs.parse.tag_document_sections") as tag_mock,
			patch.object(parse_job._ImportRunner, "_should_tag_sections", return_value=True),
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		parse_mock.assert_not_called()
		rem_mock.assert_not_called()
		sec_mock.assert_not_called()
		tag_mock.assert_not_called()
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "wiki_space"), partial_space)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")
		events = self._events(imp_name)
		for cached_event in ("parse.cached", "remediate.cached", "sections.cached", "tags.cached"):
			self.assertIn(cached_event, events)

	def test_resume_retries_failed_tag_batches_and_newly_enabled_openrouter(self):
		categories.seed_tags_filter()
		imp_name = self._make_import("Resume Key Added")

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			patch("wikify.jobs.parse.build_draft", side_effect=RuntimeError("wiki boom")),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID) as vlm_mock,
			patch.object(parse_job._ImportRunner, "_should_tag_sections", return_value=True),
			patch("wikify.engine.tagging.tag_sections", side_effect=RuntimeError("tag outage")),
			patch("wikify.jobs.parse.build_draft", side_effect=RuntimeError("wiki boom 2")),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		self.assertEqual(vlm_mock.call_count, 3)

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch.object(parse_job._ImportRunner, "_should_tag_sections", return_value=True),
			patch(
				"wikify.engine.tagging.tag_sections",
				side_effect=lambda batch, *a, **kw: [["Retried"] for _ in batch],
			) as tag_mock,
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		self.assertEqual(tag_mock.call_count, 1)
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

	def test_superseded_run_exits_without_marking_import_failed(self):
		imp_name = self._make_import("Superseded Run")

		def supersede_mid_parse(done, total):
			if done == 1:
				from wikify.jobs._util import invalidate_import_run

				stale_local = dict(frappe.local.cache)
				invalidate_import_run(imp_name)
				frappe.local.cache = stale_local

		real_parse_pdf = parse_pdf

		def wrapped_parse(*args, **kwargs):
			orig = kwargs["progress_cb"]

			def progress(done, total):
				supersede_mid_parse(done, total)
				orig(done, total)

			kwargs["progress_cb"] = progress
			return real_parse_pdf(*args, **kwargs)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			patch("wikify.jobs.parse.parse_pdf", side_effect=wrapped_parse),
		):
			parse_job.run(imp_name)

		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "Processing")
		self.assertFalse(frappe.db.get_value("Wikify Import", imp_name, "error"))

	def test_resume_rebuilds_sections_when_remediation_ran_after_earlier_sections(self):
		imp_name = self._make_import("Stale Sections Guard")

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			patch("wikify.jobs.parse.build_draft", side_effect=RuntimeError("wiki boom")),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, **kw: f"{md}\n\nIMPROVED_SENTINEL",
			),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
			patch("wikify.jobs.parse.sectionize_document", side_effect=RuntimeError("sectionize boom")),
			self.assertRaises(RuntimeError),
		):
			parse_job.run(imp_name)

		with (
			patch.object(imports_api, "is_job_enqueued", return_value=False),
			patch.object(frappe, "enqueue"),
		):
			imports_api.retry(imp_name)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.jobs.parse.parse_pdf") as parse_mock,
			patch("wikify.engine.remediate.vlm.parse_page_image") as vlm_mock,
		):
			parse_job.run(imp_name)

		self._track_space(imp_name)
		parse_mock.assert_not_called()
		vlm_mock.assert_not_called()
		sd = frappe.db.get_value("Wikify Import", imp_name, "source_document")
		markdowns = frappe.get_all("Source Section", filters={"source_document": sd}, pluck="markdown")
		self.assertTrue(any("IMPROVED_SENTINEL" in (md or "") for md in markdowns))
		self.assertEqual(frappe.db.get_value("Wikify Import", imp_name, "status"), "In Review")

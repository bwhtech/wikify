# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.engine import parse_pdf, remediate_pdf
from wikify.errors import KeyRejectedError
from wikify.tests.test_parse_pipeline import _make_sample_pdf

# Sentinel: a remediation output the fake judge rates 5/5 (vs 2/5 for anything else),
# so we can deterministically drive the "vlm improves → adopt" branch.
_MERMAID = '```mermaid\nflowchart TD\n  A["Start"] --> B["End"]\n```\nMERMAID_OK'


def _fake_chat(model, messages, label="", **kw):
	"""Offline stand-in for OpenRouter. Only the judge is exercised here (cleanup /
	vlm are patched at the engine seam); it scores 5 when the markdown carries the
	sentinel, else 2 — making adoption decisions deterministic."""
	overall = 2
	if label == "judge":
		md = messages[0]["content"][-1].get("text", "")
		overall = 5 if "MERMAID_OK" in md else 2
	content = json.dumps(
		{
			"overall": overall,
			"completeness": overall,
			"structure": overall,
			"no_hallucination": 5,
			"note": "t",
		}
	)
	return {"choices": [{"message": {"content": content}}], "usage": {}}


class TestRemediatePipeline(IntegrationTestCase):
	def setUp(self):
		# These tests assume only VISUAL pages are judged ("text pages stay
		# deterministic"); pin judge_all_pages off so the site's live Wikify Settings
		# (0.4's always-VLM toggle) can't leak in and flag the text pages.
		from wikify.engine import settings as engine_settings

		real_get = engine_settings.get
		patcher = patch(
			"wikify.engine.settings.get",
			side_effect=lambda field: 0 if field == "judge_all_pages" else real_get(field),
		)
		patcher.start()
		self.addCleanup(patcher.stop)

	def _parse(self):
		path = Path(tempfile.mkdtemp()) / "sample.pdf"
		_make_sample_pdf(str(path))
		# has_openrouter True (so the visual page is judged at parse → flagged) + a
		# fake judge; text pages are not judged (judge_all off) so stay deterministic.
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
		):
			sd = parse_pdf(str(path), title="Remediate Test")
		return sd, str(path)

	def test_remediate_all_routes_adopts_and_writes_canonical(self):
		sd, path = self._parse()
		mean_before = frappe.db.get_value("Source Document", sd, "mean_score")
		# Visual page (3) is judged 2/5 at parse → flagged for review.
		self.assertEqual(
			frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 3}, "verdict"), "review"
		)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			# Text cleanup is content-preserving (identity) → recall held → adopted.
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, model=None, project_context="", instruction="": md,
			),
			# VLM re-parse yields a mermaid-bearing transcription the judge rates 5/5.
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			result = remediate_pdf(sd, path, scope="all")

		pages = {
			p.page_no: p
			for p in frappe.get_all(
				"Source Page",
				filters={"source_document": sd},
				fields=[
					"page_no",
					"kind",
					"remediation_method",
					"remediation_adopted",
					"canonical_source",
					"canonical_markdown",
					"canonical_composite",
				],
				order_by="page_no asc",
			)
		}

		# Every page got a canonical markdown + provenance, even non-adopted ones.
		for p in pages.values():
			self.assertIsNotNone(p.canonical_markdown)
			self.assertIn(p.canonical_source, ("baseline", "cleanup", "vlm"))

		# Text page → routed to cleanup, content preserved → adopted as canonical.
		text_page = pages[1]
		self.assertEqual(text_page.kind, "text")
		self.assertEqual(text_page.remediation_method, "cleanup")
		self.assertTrue(text_page.remediation_adopted)
		self.assertEqual(text_page.canonical_source, "cleanup")

		# Visual page → routed to vlm; mermaid output beats the baseline → adopted,
		# and the mermaid survives into the canonical markdown.
		visual_page = pages[3]
		self.assertEqual(visual_page.kind, "visual")
		self.assertEqual(visual_page.remediation_method, "vlm")
		self.assertTrue(visual_page.remediation_adopted)
		self.assertEqual(visual_page.canonical_source, "vlm")
		self.assertIn("mermaid", visual_page.canonical_markdown)

		# Adopting the improved visual page lifts the canonical mean above baseline.
		canonical_mean = frappe.db.get_value("Source Document", sd, "canonical_mean")
		self.assertEqual(canonical_mean, result["canonical_mean"])
		self.assertGreater(canonical_mean, mean_before)
		self.assertGreaterEqual(result["adopted"], 1)

	def test_every_page_gets_vlm_attempt_even_with_perfect_recall(self):
		"""0.4 slice 22 — no recall gate: passing text pages still get the vlm pass."""
		sd, path = self._parse()
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, model=None, project_context="", instruction="": md,
			),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID) as vlm_mock,
		):
			remediate_pdf(sd, path, scope="all")
		total = frappe.db.count("Source Page", {"source_document": sd})
		self.assertEqual(vlm_mock.call_count, total)

	def test_vlm_failure_falls_back_to_cleanup_with_note(self):
		sd, path = self._parse()
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, model=None, project_context="", instruction="": md,
			),
			patch("wikify.engine.remediate.vlm.parse_page_image", side_effect=RuntimeError("rate limit")),
		):
			remediate_pdf(sd, path, scope="all")
		page = frappe.db.get_value(
			"Source Page",
			{"source_document": sd, "page_no": 1},
			["remediation_method", "remediation_adopted", "remediation_notes"],
			as_dict=True,
		)
		# Text page: vlm blew up, identity cleanup still adopted; the failure is on record.
		self.assertEqual(page.remediation_method, "cleanup")
		self.assertTrue(page.remediation_adopted)
		self.assertIn("vlm failed", page.remediation_notes or "")

	def test_a_made_up_logo_is_left_out_of_the_page_and_of_the_version_offered_in_review(self):
		sd, path = self._parse()
		read = "| ![Acorn logo](logo.png) | Policy |\n| --- | --- |\n\n" + "Real text of the page. " * 5
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", return_value=read),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=read),
		):
			remediate_pdf(sd, path, scope="all")
		fields = ["canonical_markdown", "remediation_markdown"]
		for page in frappe.get_all("Source Page", {"source_document": sd}, fields):
			self.assertIn("| Acorn | Policy |", page.remediation_markdown)
			for text in page.values():
				self.assertNotIn("logo.png", text)
				self.assertNotIn("| ![", text)

	def test_retry_of_failed_pages_records_candidates_without_adopting(self):
		sd, path = self._parse()
		down = RuntimeError("Failed to resolve 'openrouter.ai'")
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=down),
			patch("wikify.engine.remediate.vlm.parse_page_image", side_effect=down),
		):
			remediate_pdf(sd, path, scope="all")
		fields = ["name", "canonical_markdown", "canonical_source", "remediation_notes"]
		before = frappe.get_all("Source Page", {"source_document": sd}, fields, order_by="page_no")
		self.assertTrue(all("vlm failed" in page.remediation_notes for page in before))

		# Tag a section and attach a wiki_document to verify adopt=False preserves both.
		from wikify import categories

		categories.seed_tags_filter()
		tag_filter = categories.page_tag_filter()
		tag_id, _ = categories.ensure_value(tag_filter, f"KeepTag-{frappe.generate_hash(length=6)}")
		sections_before = frappe.get_all(
			"Source Section", {"source_document": sd}, ["name", "wiki_document"], order_by="lft asc"
		)
		self.assertTrue(sections_before)
		first_sec = sections_before[0].name
		frappe.db.set_value("Source Section", first_sec, "wiki_document", "DUMMY-WIKI-DOC")
		categories.set_values(first_sec, tag_filter, [tag_id], categories.SECTION)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, **kw: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			result = remediate_pdf(sd, path, scope="failed", adopt=False)

		self.assertEqual(result["targets"], len(before))
		sections_after = frappe.get_all(
			"Source Section", {"source_document": sd}, ["name", "wiki_document"], order_by="lft asc"
		)
		self.assertEqual([s.name for s in sections_after], [s.name for s in sections_before])
		self.assertEqual(sections_after[0].wiki_document, "DUMMY-WIKI-DOC")
		self.assertEqual(categories.values_of(first_sec, tag_filter, categories.SECTION), [tag_id])
		after = frappe.get_all(
			"Source Page",
			{"source_document": sd},
			[*fields, "remediation_method", "remediation_adopted"],
			order_by="page_no",
		)
		for old, new in zip(before, after, strict=True):
			self.assertEqual(
				(new.canonical_markdown, new.canonical_source), (old.canonical_markdown, old.canonical_source)
			)
			self.assertNotIn("vlm failed", new.remediation_notes or "")
			self.assertFalse(new.remediation_adopted)

	def test_cost_accumulates_on_page_and_document(self):
		sd, _ = self._parse()
		page = frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 1}, "name")
		from wikify.engine import store

		metrics = [{"model": "m", "cost": 0.0021}, {"model": "j", "cost": 0.0009}, {"model": "x"}]
		added = store.add_page_cost(page, metrics)
		self.assertAlmostEqual(added, 0.003)
		store.add_page_cost(page, metrics)  # additive across re-parses
		self.assertAlmostEqual(frappe.db.get_value("Source Page", page, "llm_cost"), 0.006)
		store.add_document_cost(sd, added)
		store.add_document_cost(sd, added)
		self.assertAlmostEqual(frappe.db.get_value("Source Document", sd, "llm_cost"), 0.006)

	def test_remediate_flagged_scope_skips_passing_pages(self):
		sd, path = self._parse()
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, model=None, project_context="", instruction="": md,
			),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			remediate_pdf(sd, path, scope="flagged")

		pages = {
			p.page_no: p
			for p in frappe.get_all(
				"Source Page",
				filters={"source_document": sd},
				fields=["page_no", "verdict", "remediation_method", "canonical_source"],
				order_by="page_no asc",
			)
		}
		# Passing text pages are untouched (no remediation attempt) but still get a
		# canonical = baseline; only the flagged visual page is remediated.
		self.assertFalse(pages[1].remediation_method)  # unset Select → "" (no attempt)
		self.assertEqual(pages[1].canonical_source, "baseline")
		self.assertEqual(pages[3].remediation_method, "vlm")
		self.assertEqual(pages[3].canonical_source, "vlm")

	def test_flagged_run_keeps_versions_adopted_by_an_earlier_run(self):
		sd, path = self._parse()
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch(
				"wikify.engine.remediate.clean_markdown",
				side_effect=lambda md, model=None, project_context="", instruction="": md,
			),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			remediate_pdf(sd, path, scope="all")
			adopted = frappe.db.get_value(
				"Source Page",
				{"source_document": sd, "page_no": 1},
				["canonical_source", "canonical_markdown", "canonical_composite"],
				as_dict=True,
			)
			self.assertEqual(adopted.canonical_source, "cleanup")
			remediate_pdf(sd, path, scope="flagged")

		after = frappe.db.get_value(
			"Source Page",
			{"source_document": sd, "page_no": 1},
			["canonical_source", "canonical_markdown", "canonical_composite"],
			as_dict=True,
		)
		self.assertEqual(after, adopted)

	def test_reparse_without_adopt_keeps_canonical_and_stores_a_preview(self):
		from wikify.engine.reparse import reparse_page

		sd, path = self._parse()
		page = frappe.db.get_value("Source Page", {"source_document": sd, "page_no": 3}, "name")
		before = frappe.db.get_value(
			"Source Page",
			page,
			["canonical_markdown", "canonical_source", "remediation_markdown"],
			as_dict=True,
		)
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			result = reparse_page(sd, path, 3, instruction="Drop the footer", adopt=False)

		after = frappe.db.get_value(
			"Source Page",
			page,
			[
				"canonical_markdown",
				"canonical_source",
				"remediation_markdown",
				"preview_markdown",
				"preview_composite",
				"preview_instruction",
			],
			as_dict=True,
		)
		self.assertEqual(
			(after.canonical_markdown, after.canonical_source, after.remediation_markdown),
			(before.canonical_markdown, before.canonical_source, before.remediation_markdown),
		)
		self.assertIn("MERMAID_OK", after.preview_markdown)
		self.assertEqual(after.preview_composite, result["composite"])
		self.assertEqual(after.preview_instruction, "Drop the footer")

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.verify.harness.judge_page", side_effect=KeyRejectedError("Key rejected.")),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			reparse_page(sd, path, 3, instruction="A paid read", adopt=False)
		instruction, notes = frappe.db.get_value(
			"Source Page", page, ["preview_instruction", "preview_notes"]
		)
		self.assertEqual(instruction, "A paid read")
		self.assertIn("judge failed: Key rejected.", notes)


class TestRemediateTargets(IntegrationTestCase):
	def test_failed_scope_picks_only_pages_still_on_a_failed_first_parse(self):
		from wikify.engine.remediate import is_target

		def page(notes, source):
			return {"remediation_notes": notes, "canonical_source": source, "verdict": "review"}

		self.assertTrue(is_target(page("vlm failed: 400", "baseline"), "failed"))
		self.assertFalse(is_target(page("vlm failed: 400", "cleanup"), "failed"))
		self.assertFalse(is_target(page("low text recall", "baseline"), "failed"))
		self.assertFalse(is_target(page(None, None), "failed"))

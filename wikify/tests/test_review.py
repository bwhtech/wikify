# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from wikify.api import review as review_api
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.engine.review import ReviewQueue, preview, rules
from wikify.engine.review.suggestions import alternative
from wikify.errors import ReadableError
from wikify.jobs import review as review_job
from wikify.tests import _cleanup
from wikify.tests._projects import make_project, make_user

THRESHOLD = 0.70
CLEAN_TABLE = "| a | b |\n|---|---|\n| 1 | 2 |"
BROKEN_TABLE = "| a | b |\n| 1 | 2 |"


def page(page_no, **values):
	row = {
		"name": f"page-{page_no}",
		"page_no": page_no,
		"kind": "text",
		"image": None,
		"composite": 0.95,
		"canonical_composite": 0.95,
		"canonical_source": "baseline",
		"canonical_markdown": "Plain page text that is long enough to count as content.",
		"baseline_markdown": "Plain page text that is long enough to count as content.",
		"notes": None,
		"text_recall": 0.99,
		"extra_ratio": 0.01,
		"table_score": None,
		"judge_score": None,
		"remediation_method": None,
		"remediation_markdown": None,
		"remediation_composite": None,
		"remediation_notes": None,
	}
	return frappe._dict({**row, **values})


def section(name, **values):
	row = {
		"name": name,
		"title": name.title(),
		"page_start": 1,
		"page_end": 1,
		"is_group": 0,
		"include_in_wiki": 1,
		"markdown": "Body",
		"wiki_document": f"wiki-{name}",
		"content": "Body",
	}
	return frappe._dict({**row, **values})


def detect(pages, sections=()):
	return rules.detect("doc", pages, list(sections), THRESHOLD)


def codes(issues):
	return sorted(i["code"] for i in issues)


class TestReviewRules(IntegrationTestCase):
	def test_clean_document_has_no_issues(self):
		self.assertEqual(detect([page(1), page(2)], [section("intro")]), [])

	def test_low_score_with_missing_text_blocks(self):
		low = page(3, canonical_composite=0.5, notes="low text recall — possible dropped content")
		(found,) = detect([page(1), low])
		self.assertEqual(found["code"], "page_low_score")
		self.assertEqual(found["severity"], "blocks")
		self.assertEqual(found["title"], "Some text on this page is missing")
		self.assertEqual(found["pages"], [3])

	def test_low_score_about_a_table_is_a_table_review(self):
		low = page(1, canonical_composite=0.6, notes="table present but not reproduced")
		(found,) = detect([low])
		self.assertEqual((found["severity"], found["category"]), ("review", "tables"))

	def test_many_vision_failures_group_into_one_document_item(self):
		failed = [page(n, remediation_notes="vlm failed: 400 Bad Request") for n in range(1, 13)]
		issues = detect(failed)
		self.assertEqual(codes(issues), ["doc_vision_failed"])
		self.assertIn("400 Bad Request", issues[0]["reason"])
		self.assertEqual((issues[0]["pages"], issues[0]["first_page"]), ([], 1))

	def test_document_vision_failure_offers_a_retry(self):
		from wikify.engine.review.suggestions import suggestions_for

		(found,) = detect([page(n, remediation_notes="vlm failed: timeout") for n in range(1, 13)])
		with patch("wikify.engine.review.suggestions.llm.has_openrouter", return_value=True):
			(retry,) = suggestions_for(found, None, None)
		self.assertEqual((retry["id"], retry["recommended"]), ("retry_vision", True))

	def test_few_vision_failures_stay_per_page(self):
		pages = [page(n) for n in range(1, 21)]
		pages[4] = page(5, remediation_notes="vlm failed: timeout")
		self.assertEqual(codes(detect(pages)), ["page_vision_failed"])

	def test_vision_failure_on_an_adopted_page_is_not_an_issue(self):
		adopted = page(1, canonical_source="cleanup", remediation_notes="vlm failed: timeout")
		self.assertEqual(detect([adopted, *[page(n) for n in range(2, 10)]]), [])

	def test_visual_page_with_only_an_image(self):
		visual = page(1, kind="visual", canonical_markdown="![Source page](/files/p1.png)")
		self.assertEqual(codes(detect([visual])), ["page_image_only"])

	def test_broken_markup_on_the_wiki_page_makes_a_blocking_item(self):
		(found,) = detect([page(1)], [section("intro", content=BROKEN_TABLE)])
		self.assertEqual(
			(found["code"], found["severity"], found["category"]), ("section_lint", "blocks", "tables")
		)
		self.assertEqual(found["title"], "A table lost its header line")

	def test_unclosed_fence_alone_is_formatting(self):
		(found,) = detect([page(1)], [section("intro", content="```\ncode")])
		self.assertEqual(found["category"], "formatting")

	def test_lint_reads_the_wiki_page_not_the_section(self):
		self.assertEqual(detect([page(1)], [section("intro", markdown=BROKEN_TABLE)]), [])
		self.assertEqual(detect([page(1)], [section("intro", content=BROKEN_TABLE, wiki_document=None)]), [])

	def test_a_page_shared_by_two_sections_names_the_other_as_also_on(self):
		low = page(1, canonical_composite=0.5)
		sections = [section("intro", page_end=2), section("scope"), section("book", is_group=1, page_end=9)]
		(found,) = detect([low], sections)
		self.assertEqual(found["target"]["wiki_document"], "wiki-scope")
		self.assertEqual(found["target"]["also_on"], [{"section": "Intro", "wiki_document": "wiki-intro"}])

	def test_page_issue_points_at_its_wiki_page_and_follows_its_content(self):
		low = page(1, canonical_composite=0.5)
		(found,) = detect([low], [section("intro")])
		self.assertEqual(found["target"]["wiki_document"], "wiki-intro")
		(edited,) = detect([low], [section("intro", content="Edited")])
		self.assertNotEqual(found["fingerprint"], edited["fingerprint"])

	def test_baseline_only_page_with_default_zero_canonical_composite_uses_baseline_score(self):
		passing = page(1, composite=0.95, canonical_composite=0.0, canonical_source="", canonical_markdown="")
		failing = page(2, composite=0.5, canonical_composite=0.0, canonical_source="", canonical_markdown="")
		issues = detect([passing, failing])
		self.assertEqual([i["pages"] for i in issues], [[2]])


class TestCandidates(IntegrationTestCase):
	def test_baseline_page_offers_the_unadopted_remediation(self):
		row = page(1, remediation_method="cleanup", remediation_markdown="Cleaner text")
		self.assertEqual(alternative(row)["source"], "cleanup")

	def test_baseline_only_page_never_offers_baseline_as_an_alternative(self):
		legacy = page(1, composite=0.5, canonical_composite=0.0, canonical_source="", canonical_markdown="")
		self.assertIsNone(alternative(legacy))
		cropped = page(
			2,
			composite=0.5,
			canonical_composite=0.5,
			canonical_source="baseline",
			canonical_markdown="First parse\n\n![Source page](/files/p2.png)",
			baseline_markdown="First parse",
		)
		self.assertIsNone(alternative(cropped))

	def test_adopted_page_offers_the_first_parse(self):
		row = page(
			1,
			canonical_source="vlm",
			canonical_markdown="Vision text",
			remediation_method="vlm",
			remediation_markdown="Vision text",
			remediation_adopted=1,
			baseline_markdown="First parse",
		)
		self.assertEqual(alternative(row)["source"], "baseline")

	def test_a_preview_comes_before_the_stored_versions(self):
		row = page(1, remediation_method="cleanup", remediation_markdown="Cleaner", preview_markdown="New")
		self.assertEqual(alternative(row)["source"], "preview")


class ReviewFixture(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("Review")
		self.addCleanup(_cleanup.delete_project, self.project)
		self.sd = frappe.get_doc(
			{
				"doctype": "Source Document",
				"title": "Review doc",
				"project": self.project,
				"pdf": "/files/r.pdf",
				"page_count": 3,
			}
		).insert(ignore_permissions=True)
		self.imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Review doc",
				"project": self.project,
				"pdf": "/files/r.pdf",
				"status": "In Review",
				"source_document": self.sd.name,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_document, self.sd.name)
		for page_no in (1, 2, 3):
			frappe.get_doc(
				{
					"doctype": "Source Page",
					"source_document": self.sd.name,
					"page_no": page_no,
					"kind": "text",
					"composite": 0.95,
					"canonical_composite": 0.95,
					"canonical_source": "baseline",
					"canonical_markdown": f"Sheet {page_no} text that is long enough to count.",
				}
			).insert(ignore_permissions=True)
		store.replace_sections(
			self.sd.name,
			[
				Section(
					title="Intro",
					level=1,
					hierarchy_path=["Intro"],
					page_start=1,
					page_end=3,
					markdown=CLEAN_TABLE,
				)
			],
		)
		space = generate_wiki(
			self.sd.name,
			new_space={"space_name": "Review doc", "route": "review-" + frappe.generate_hash(length=8)},
		)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, space)
		self.imp.db_set("wiki_space", space)
		self.section = frappe.db.get_value(
			"Source Section",
			{"source_document": self.sd.name},
			["name", "markdown", "wiki_document"],
			as_dict=True,
		)
		self.wiki = self.section.wiki_document
		self.low = frappe.db.get_value("Source Page", {"source_document": self.sd.name, "page_no": 2})
		frappe.db.set_value(
			"Source Page",
			self.low,
			{
				"canonical_composite": 0.5,
				"notes": "low text recall",
				"remediation_method": "vlm",
				"remediation_markdown": "A much better read of the second sheet.",
				"remediation_composite": 0.93,
			},
		)
		self.issue_id = f"page_low_score:{self.low}"
		self.addCleanup(frappe.set_user, "Administrator")

	def wiki_content(self):
		return frappe.db.get_value("Wiki Document", self.wiki, "content")

	def break_the_table(self):
		store.set_wiki_content(self.wiki, BROKEN_TABLE)
		return f"section_lint:{self.section.name}"


class TestReviewApi(ReviewFixture):
	def test_overview_counts(self):
		result = review_api.get_review(self.imp.name)
		self.assertEqual(result["summary"], {"pages": 3, "open": 1, "blocks": 1, "reviewed": 0, "fixable": 1})
		self.assertEqual(result["issues"][0]["target"]["wiki_document"], self.wiki)
		self.assertEqual(result["issues"][0]["suggested"], "Use the vision model version")
		self.assertTrue(result["issues"][0]["fixable"])

	def test_issue_detail_lists_the_fixes(self):
		detail = review_api.get_issue(self.imp.name, self.issue_id)
		self.assertEqual(detail["content"], CLEAN_TABLE)
		candidate = detail["suggestions"][0]
		self.assertEqual(candidate["id"], "use_candidate")
		self.assertTrue(candidate["recommended"])
		self.assertNotIn("make", candidate)
		self.assertIn("The version in use scores 50.", candidate["detail"])
		self.assertEqual(candidate["warning"], "Replaces earlier edits to this page.")
		self.assertEqual(candidate["ai"], {"pages": 0, "cost": 0, "seconds": 0})

	def test_preview_shows_the_recommended_fix_and_writes_nothing(self):
		decisions = frappe.db.count("Wikify Review Decision", {"source_document": self.sd.name})
		result = review_api.preview_fix(self.imp.name, self.issue_id)

		self.assertTrue(result["previewable"])
		self.assertEqual((result["suggestion"], result["wiki_document"]), ("use_candidate", self.wiki))
		self.assertIn('data-change="added"', result["html"])
		self.assertIn("A much better read of the second sheet.", result["html"])
		self.assertIn('data-change="removed"', result["html"])
		self.assertEqual(self.wiki_content(), CLEAN_TABLE)
		self.assertEqual(
			frappe.db.count("Wikify Review Decision", {"source_document": self.sd.name}), decisions
		)

	def test_preview_matches_what_apply_writes(self):
		spot = self.break_the_table()
		result = review_api.preview_fix(self.imp.name, spot)
		review_api.apply(self.imp.name, spot, result["suggestion"])
		self.assertEqual(result["html"], preview.preview_html(BROKEN_TABLE, self.wiki_content()))

	def test_preview_is_off_for_a_fix_that_needs_a_model_call(self):
		with patch("wikify.engine.review.suggestions.llm.has_openrouter", return_value=True):
			offered = [s["id"] for s in review_api.get_issue(self.imp.name, self.issue_id)["suggestions"]]
			result = review_api.preview_fix(self.imp.name, self.issue_id, "reparse")
		self.assertIn("reparse", offered)
		self.assertEqual(result, {"previewable": False})

	def test_preview_is_off_for_a_settled_spot(self):
		review_api.accept(self.imp.name, self.issue_id)
		self.assertEqual(review_api.preview_fix(self.imp.name, self.issue_id), {"previewable": False})

	def test_apply_writes_the_wiki_and_leaves_the_source_alone(self):
		result = review_api.apply(self.imp.name, self.issue_id, "use_candidate")

		self.assertEqual(result["outcome"], "Use the vision model version of page 2")
		self.assertIn("A much better read of the second sheet.", self.wiki_content())
		self.assertEqual(
			frappe.db.get_value("Source Page", self.low, "canonical_markdown"),
			"Sheet 2 text that is long enough to count.",
		)
		self.assertEqual(frappe.db.get_value("Source Section", self.section.name, "markdown"), CLEAN_TABLE)
		decision = frappe.get_last_doc("Wikify Review Decision", {"source_document": self.sd.name})
		self.assertEqual(result["decision"], decision.name)
		self.assertEqual(
			(decision.wiki_document, decision.content_before, decision.content_after),
			(self.wiki, CLEAN_TABLE, self.wiki_content()),
		)
		review = review_api.get_review(self.imp.name)
		self.assertEqual(review["summary"]["open"], 0)
		self.assertTrue(review["reviewed"][0]["can_undo"])
		self.assertTrue(
			frappe.db.exists("Import Log Entry", {"import": self.imp.name, "message": ["like", "Fixed:%"]})
		)

	def test_undo_restores_the_page_and_reopens_the_spot(self):
		review_api.apply(self.imp.name, self.issue_id, "use_candidate")
		decision = review_api.get_review(self.imp.name)["reviewed"][0]["name"]

		review_api.undo(self.imp.name, decision)

		self.assertEqual(self.wiki_content(), CLEAN_TABLE)
		self.assertEqual(review_api.get_review(self.imp.name)["summary"]["open"], 1)

	def test_undo_refuses_when_the_page_changed_after_the_fix(self):
		review_api.apply(self.imp.name, self.issue_id, "use_candidate")
		store.set_wiki_content(self.wiki, "Edited in the Wiki app")
		reviewed = review_api.get_review(self.imp.name)["reviewed"][0]
		self.assertFalse(reviewed["can_undo"])

		with self.assertRaises(frappe.ValidationError):
			review_api.undo(self.imp.name, reviewed["name"])
		self.assertEqual(self.wiki_content(), "Edited in the Wiki app")

	def test_a_page_issue_closes_by_decision_and_notes_later_edits(self):
		review_api.accept(self.imp.name, self.issue_id)
		store.set_wiki_content(self.wiki, "Edited later")

		review = review_api.get_review(self.imp.name)
		self.assertEqual(review["summary"]["open"], 0)
		self.assertTrue(review["reviewed"][0]["changed"])
		review_api.reopen(self.imp.name, self.issue_id)
		self.assertEqual(review_api.get_review(self.imp.name)["summary"]["open"], 1)

	def test_page_image_adds_the_picture_to_the_wiki_page(self):
		frappe.db.set_value("Source Page", self.low, {"image": "/files/p2.png", "remediation_markdown": ""})
		review_api.apply(self.imp.name, self.issue_id, "page_image")
		self.assertEqual(self.wiki_content(), f"{CLEAN_TABLE}\n\n![Page 2](/files/p2.png)\n")
		self.assertEqual(review_api.get_review(self.imp.name)["summary"]["open"], 0)

	def test_lint_fix_repairs_the_wiki_page_and_the_spot_goes(self):
		issue_id = self.break_the_table()
		ids = [s["id"] for s in review_api.get_issue(self.imp.name, issue_id)["suggestions"]]
		self.assertEqual(ids[0], "fix_separators")

		review_api.apply(self.imp.name, issue_id, "fix_separators")

		self.assertEqual(self.wiki_content(), CLEAN_TABLE)
		review = review_api.get_review(self.imp.name)
		self.assertNotIn(issue_id, [i["id"] for i in review["issues"]])
		done = next(d for d in review["reviewed"] if d["issue_id"] == issue_id)
		self.assertEqual((done["exists"], done["can_undo"]), (False, True))

	def test_apply_refuses_a_page_that_changed_since_it_was_opened(self):
		issue_id = self.break_the_table()
		seen = review_api.get_issue(self.imp.name, issue_id)["fingerprint"]
		store.set_wiki_content(self.wiki, BROKEN_TABLE + "\n\nMore")
		with self.assertRaises(frappe.ValidationError):
			review_api.apply(self.imp.name, issue_id, "fix_separators", fingerprint=seen)

	def test_a_fix_that_is_not_offered_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			review_api.apply(self.imp.name, self.issue_id, "close_fence")

	def test_writes_are_refused_unless_in_review(self):
		self.imp.db_set("status", "Published")
		self.assertTrue(review_api.get_review(self.imp.name)["read_only"])
		with self.assertRaises(frappe.ValidationError):
			review_api.accept(self.imp.name, self.issue_id)
		with self.assertRaises(frappe.ValidationError):
			review_api.apply(self.imp.name, self.issue_id, "use_candidate")

	def test_user_without_access_cannot_read_or_accept(self):
		frappe.set_user(make_user("review-other@example.com"))
		with self.assertRaises(frappe.PermissionError):
			review_api.get_review(self.imp.name)
		with self.assertRaises(frappe.PermissionError):
			review_api.accept(self.imp.name, self.issue_id)

	def test_a_reread_is_offered_as_the_new_reading(self):
		frappe.db.set_value(
			"Source Page",
			self.low,
			{
				"preview_markdown": "The re-read second sheet.",
				"preview_composite": 0.95,
				"preview_instruction": "Drop the footer",
			},
		)
		detail = review_api.get_issue(self.imp.name, self.issue_id)
		self.assertEqual(detail["suggestions"][0]["label"], "Use the new reading")
		self.assertIn("Drop the footer", detail["suggestions"][0]["detail"])

		review_api.apply(self.imp.name, self.issue_id, "use_candidate")
		self.assertIn("The re-read second sheet.", self.wiki_content())
		self.assertEqual(
			review_api.get_review(self.imp.name)["reviewed"][0]["instruction"], "Drop the footer"
		)

	def test_reread_is_offered_with_a_key_but_cannot_be_applied(self):
		with patch("wikify.engine.llm.has_openrouter", return_value=True):
			ids = [s["id"] for s in review_api.get_issue(self.imp.name, self.issue_id)["suggestions"]]
			self.assertIn("reparse", ids)
			with self.assertRaises(frappe.ValidationError):
				review_api.apply(self.imp.name, self.issue_id, "reparse")

	def test_preview_reparse_queues_one_job_per_page(self):
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.api.review.is_job_enqueued", return_value=False),
			patch("frappe.enqueue") as enqueue,
		):
			self.assertEqual(review_api.preview_reparse(self.imp.name, 2, "  Drop it  "), {"queued": True})
		kwargs = enqueue.call_args.kwargs
		self.assertEqual(kwargs["job_id"], f"review-preview:{self.low}")
		self.assertEqual((kwargs["page_no"], kwargs["instruction"]), (2, "Drop it"))

	def test_preview_reparse_needs_a_model_key(self):
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=False),
			self.assertRaises(frappe.ValidationError),
		):
			review_api.preview_reparse(self.imp.name, 2)

	def test_preview_job_reports_success_and_failure(self):
		events = []
		with (
			patch("wikify.engine.store.get_import_pdf_path", return_value="/tmp/r.pdf"),
			patch("frappe.publish_realtime", lambda event, payload, **kw: events.append((event, payload))),
			patch("frappe.log_error"),
		):
			with patch.object(review_job, "reparse_page", return_value={"composite": 0.88}):
				review_job.preview(self.imp.name, 2)
			with patch.object(
				review_job, "reparse_page", side_effect=requests.HTTPError("402 Payment Required")
			):
				review_job.preview(self.imp.name, 2)
		self.assertEqual(
			events,
			[
				(
					"wikify_review_preview",
					{
						"import": self.imp.name,
						"page_no": 2,
						"ok": True,
						"score": "88 out of 100, a fair match with the PDF page",
					},
				),
				(
					"wikify_review_preview",
					{"import": self.imp.name, "page_no": 2, "ok": False, "error": "402 Payment Required"},
				),
			],
		)


class TestFixAll(ReviewFixture):
	def run_fix_all(self):
		events = []
		with patch(
			"frappe.publish_realtime",
			lambda event, payload, **kw: event == "wikify_review_fix_all" and events.append(payload),
		):
			review_job.fix_all(self.imp.name)
		return events

	def test_fix_all_queues_one_job_and_counts_the_spots(self):
		with (
			patch("wikify.api.review.is_job_enqueued", return_value=False),
			patch("frappe.enqueue") as enqueue,
		):
			self.assertEqual(review_api.fix_all(self.imp.name), {"queued": True, "count": 1})
		self.assertEqual(enqueue.call_args.kwargs["job_id"], f"review-fix-all:{self.imp.name}")

	def test_fix_all_applies_each_suggested_fix_once(self):
		events = self.run_fix_all()

		self.assertIn("A much better read of the second sheet.", self.wiki_content())
		decisions = frappe.get_all("Wikify Review Decision", filters={"source_document": self.sd.name})
		self.assertEqual(len(decisions), 1)
		self.assertEqual(events[-1], {"import": self.imp.name, "done": 1, "total": 1, "fixed": 1})
		self.assertEqual(review_api.get_review(self.imp.name)["summary"]["open"], 0)

	def test_a_spot_whose_fix_fails_stays_open_and_is_logged(self):
		with (
			patch("wikify.engine.review.actions.apply", side_effect=ReadableError("model down")),
			patch("frappe.log_error"),
		):
			events = self.run_fix_all()

		self.assertEqual(events[-1]["fixed"], 0)
		self.assertEqual(review_api.get_review(self.imp.name)["summary"]["open"], 1)
		self.assertTrue(
			frappe.db.exists(
				"Import Log Entry",
				{"import": self.imp.name, "level": "error", "message": ["like", "%model down%"]},
			)
		)

	def test_a_reread_fix_reads_the_page_then_uses_the_new_reading(self):
		frappe.db.set_value("Source Page", self.low, {"remediation_markdown": "", "remediation_method": None})

		def reread(source_document, pdf_path, page_no, **kwargs):
			frappe.db.set_value(
				"Source Page", self.low, {"preview_markdown": "Read again.", "preview_composite": 0.9}
			)
			return {"markdown": "Read again."}

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.store.get_import_pdf_path", return_value="/tmp/r.pdf"),
			patch.object(review_job, "reparse_page", side_effect=reread),
		):
			self.run_fix_all()

		self.assertIn("Read again.", self.wiki_content())

	def test_a_reread_that_changes_nothing_does_not_use_another_stored_version(self):
		in_use = frappe.db.get_value("Source Page", self.low, "canonical_markdown")
		before = self.wiki_content()

		def reread(*args, **kwargs):
			frappe.db.set_value("Source Page", self.low, {"preview_markdown": in_use})

		queue = ReviewQueue(self.sd.name, self.imp.name)
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.store.get_import_pdf_path", return_value="/tmp/r.pdf"),
			patch.object(review_job, "reparse_page", side_effect=reread),
			self.assertRaises(ReadableError),
		):
			review_job.fix_with(self.imp, queue, queue.find(self.issue_id), "reparse")
		self.assertEqual(self.wiki_content(), before)

	def test_fix_all_skips_passing_baseline_only_pages_and_avoids_noop_use_candidate(self):
		passing = frappe.db.get_value("Source Page", {"source_document": self.sd.name, "page_no": 1})
		frappe.db.set_value(
			"Source Page",
			passing,
			{
				"composite": 1.0,
				"baseline_markdown": "Sheet 1 text that is long enough to count.",
				"canonical_composite": 0.0,
				"canonical_source": "",
				"canonical_markdown": "",
			},
		)
		frappe.db.set_value(
			"Source Page",
			self.low,
			{
				"composite": 0.5,
				"baseline_markdown": "Sheet 2 text that is long enough to count.",
				"canonical_composite": 0.0,
				"canonical_source": "",
				"canonical_markdown": "",
				"remediation_method": "",
				"remediation_markdown": "",
				"image": "/files/p2.png",
			},
		)
		with patch("wikify.engine.llm.has_openrouter", return_value=False):
			overview = review_api.get_review(self.imp.name)
			self.assertEqual([i["id"] for i in overview["issues"]], [self.issue_id])
			self.assertEqual(overview["issues"][0]["suggested"], "Add the page as an image")

			events = self.run_fix_all()
		self.assertEqual(events[-1], {"import": self.imp.name, "done": 1, "total": 1, "fixed": 1})
		self.assertIn("![Page 2](/files/p2.png)", self.wiki_content())


class TestAutoFixPlan(ReviewFixture):
	def only_offer_a_reread(self):
		frappe.db.set_value("Source Page", self.low, {"remediation_markdown": "", "remediation_method": None})
		key = patch("wikify.engine.llm.has_openrouter", return_value=True)
		key.start()
		self.addCleanup(key.stop)

	def plan(self, per_page=None, stopped=None):
		pages = lambda count: per_page and {key: value * count for key, value in per_page.items()}  # noqa: E731
		with (
			patch("wikify.engine.review.cost.estimate.for_pages", side_effect=pages),
			patch("wikify.engine.review.cost.spend.stop_reason", return_value=stopped),
		):
			return review_api.get_auto_fix_plan(self.imp.name)

	def test_a_fix_that_only_edits_the_wiki_is_free(self):
		plan = self.plan(per_page={"cost": 0.01, "seconds": 2}, stopped="Stopped")
		(spot,) = plan["spots"]
		self.assertEqual((spot["id"], spot["fix"]), (self.issue_id, "Use the vision model version"))
		self.assertFalse(spot["uses_ai"])
		self.assertEqual(plan["ai"], {"pages": 0, "cost": 0, "seconds": 0})
		self.assertIsNone(plan["ai_stopped"])

	def test_a_reread_costs_one_page_and_takes_longer_than_a_page_of_an_import(self):
		self.only_offer_a_reread()
		plan = self.plan(per_page={"cost": 0.01, "seconds": 2})
		self.assertTrue(plan["spots"][0]["uses_ai"])
		self.assertEqual(plan["ai"], {"pages": 1, "cost": 0.01, "seconds": 15})

	def test_the_cost_is_unknown_without_a_finished_document(self):
		self.only_offer_a_reread()
		self.assertEqual(self.plan()["ai"], {"pages": 1, "cost": None, "seconds": 15})

	def test_the_plan_says_when_ai_work_is_stopped(self):
		self.only_offer_a_reread()
		self.assertEqual(self.plan(stopped="The limit is reached.")["ai_stopped"], "The limit is reached.")

	def test_the_vision_pass_counts_every_failed_page(self):
		frappe.db.set_value(
			"Source Page", {"source_document": self.sd.name}, "remediation_notes", "vlm failed: timeout"
		)
		self.only_offer_a_reread()
		plan = self.plan(per_page={"cost": 0.01, "seconds": 2})
		self.assertIn(f"doc_vision_failed:{self.sd.name}", [spot["id"] for spot in plan["spots"]])
		self.assertEqual(plan["ai"], {"pages": 4, "cost": 0.04, "seconds": 21})

	def test_only_a_user_who_may_fix_the_spots_gets_the_plan(self):
		self.imp.db_set("status", "Published")
		with self.assertRaises(frappe.ValidationError):
			review_api.get_auto_fix_plan(self.imp.name)
		self.imp.db_set("status", "In Review")
		frappe.set_user(make_user("review-plan@example.com"))
		with self.assertRaises(frappe.PermissionError):
			review_api.get_auto_fix_plan(self.imp.name)


class TestRegions(IntegrationTestCase):
	def pdf_with_a_table(self) -> str:
		import tempfile
		from pathlib import Path

		import fitz

		document = fitz.open()
		page = document.new_page(width=600, height=800)
		for row in range(4):
			for column in range(3):
				x, y = 100 + column * 120, 200 + row * 40
				page.draw_rect(fitz.Rect(x, y, x + 120, y + 40), color=(0, 0, 0), width=1)
				page.insert_text((x + 8, y + 25), f"R{row}C{column}", fontsize=10)
		path = str(Path(tempfile.mkdtemp()) / "table.pdf")
		document.save(path)
		return path

	def spot(self, category: str) -> dict:
		return {
			"category": category,
			"title": "A table on this page did not come through",
			"target": {"doctype": "Source Page", "page_no": 1},
		}

	def test_a_table_spot_outlines_the_table_on_its_page(self):
		from wikify.engine.review import regions

		(region,) = regions.for_issue(self.pdf_with_a_table(), self.spot("tables"))
		self.assertEqual(region["label"], "Table")
		x0, y0, x1, y1 = region["box"]
		table = (100 / 600, 200 / 800, 460 / 600, 360 / 800)
		self.assertTrue(table[0] <= x0 < x1 <= table[2] and table[1] <= y0 < y1 <= table[3], region["box"])

	def test_a_text_spot_has_no_region(self):
		from wikify.engine.review import regions

		self.assertEqual(regions.for_issue(self.pdf_with_a_table(), self.spot("text")), [])


class TestPreviewMarks(IntegrationTestCase):
	def test_a_fenced_block_with_blank_lines_stays_whole(self):
		markdown = "Intro\n\n```\nline one\n\nline two\n```\n\nEnd"
		self.assertEqual(preview.blocks(markdown), ["Intro", "```\nline one\n\nline two\n```", "End"])

	def test_an_unclosed_fence_runs_to_the_end(self):
		self.assertEqual(preview.blocks("Intro\n\n```\ncode\n\nmore"), ["Intro", "```\ncode\n\nmore"])

	def test_a_removed_unclosed_fence_is_closed_inside_its_mark(self):
		html = preview.preview_html("Intro\n\n```\ncode", "Intro\n\n```\ncode\n```")
		self.assertEqual(html.count('class="wikify-change"'), 2)
		self.assertNotIn("&lt;/div&gt;", html)

	def test_a_spacing_only_change_is_not_marked(self):
		self.assertEqual(preview.marked("Same text \n\nOld", "Same text\n\nOld"), "Same text\n\nOld")

	def test_marks_added_changed_and_removed_blocks(self):
		marked = preview.marked("Same\n\nOld text\n\nGone", "Same\n\nNew text\n\nExtra")
		self.assertEqual(
			marked,
			"\n\n".join(
				[
					"Same",
					preview.wrap("Old text", "removed"),
					preview.wrap("Gone", "removed"),
					preview.wrap("New text", "added"),
					preview.wrap("Extra", "added"),
				]
			),
		)
		self.assertEqual(preview.marked("Keep\n\nGone", "Keep"), "Keep\n\n" + preview.wrap("Gone", "removed"))

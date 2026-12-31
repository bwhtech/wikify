import json
import unittest
from datetime import datetime, timedelta

import frappe
from frappe.tests import IntegrationTestCase

from wikify.api import activity as activity_api
from wikify.engine.activity import Context, fold
from wikify.jobs._util import log, next_log_seq, start_run
from wikify.tests import _cleanup
from wikify.tests._projects import make_project, make_user
from wikify.tests.test_palette import make_import

START = datetime(2026, 12, 2, 11, 30)


class Log:
	"""Builds Import Log Entry rows the way `get_activity` reads them."""

	def __init__(self):
		self.rows = []

	def add(
		self, event, meta=None, run="r1", stage="parse", level="info", message="", owner="me", minutes=None
	):
		meta = {**(meta or {}), "event": event}
		if run:
			meta["run"] = run
		seq = len(self.rows)
		self.rows.append(
			{
				"idx_seq": seq,
				"level": level,
				"stage": stage,
				"message": message or event,
				"details": json.dumps(meta),
				"creation": START + timedelta(minutes=seq if minutes is None else minutes),
				"owner": owner,
			}
		)
		return self

	def import_run(self, run="r1", until=None):
		self.add("parse.start", run=run)
		for page_no, score in enumerate([0.97, 0.6, 0.85], start=1):
			self.add(
				"parse.page",
				{"page_no": page_no, "total": 3, "kind": "text", "composite": score},
				run=run,
			)
		if until == "read":
			return self
		self.add("remediate.start", {"pages": 3}, run=run)
		pages_meta = [
			{"adopted": False, "before": 0.97, "after": 0.95, "vision_failed": True},
			{"adopted": True, "before": 0.6, "after": 0.91, "vision_failed": False},
			{"adopted": True, "before": 0.85, "after": 0.9, "vision_failed": False},
		]
		for page_no, meta in enumerate(pages_meta, start=1):
			self.add("remediate.page", {"page_no": page_no, "total": 3, **meta}, run=run)
		self.add("sections.done", {"sections": 2, "top_level": 1}, run=run)
		if until == "sections":
			return self
		self.add("remediate.done", {"adopted": 2, "targets": 3}, run=run)
		self.add("parse.done", {"pages": 3, "sections": 2}, run=run)
		if until == "build":
			return self
		self.add("build.done", {"pages": 2, "groups": 1}, run=run)
		return self


def context(status="In Review", minutes=30, **kwargs):
	return Context(
		user="me", now=START + timedelta(minutes=minutes), status=status, full_name=str.upper, **kwargs
	)


def titles(run):
	return [(step["status"], step["title"]) for step in run["steps"]]


class TestImportRun(unittest.TestCase):
	def test_a_finished_import_reads_as_four_plain_steps(self):
		[run] = fold(Log().import_run().rows, context())
		self.assertEqual(run["title"], "Imported the PDF")
		self.assertEqual(run["by"], "You")
		self.assertEqual(
			titles(run),
			[
				("done", "Read 3 pages"),
				("warn", "Improved 2 pages"),
				("done", "Split into 2 sections"),
				("done", "Built the wiki"),
			],
		)
		read, improve, sections, build = run["steps"]
		self.assertEqual(read["detail"]["good"], 1)
		self.assertEqual([(p["page_no"], p["quality"]) for p in read["detail"]["pages"]], [(2, 60), (3, 85)])
		self.assertEqual(improve["note"], "The vision pass failed on 1 page. It keeps its first reading.")
		self.assertEqual([p["page_no"] for p in improve["detail"]["pages"]], [2, 3])
		self.assertEqual(sections["summary"], "Under 1 top-level heading")
		self.assertEqual(build["summary"], "2 pages in 1 group")
		self.assertEqual(read["start"], START)
		self.assertEqual(improve["start"], read["end"])

	def test_no_engine_words_or_raw_scores_reach_the_reader(self):
		text = json.dumps(fold(Log().import_run().rows, context()), default=str)
		for word in ("vlm", "baseline", "dual-pass", "0.6", "Δ"):
			self.assertNotIn(word, text)

	def test_a_running_import_shows_progress_and_pending_steps(self):
		[run] = fold(Log().import_run(until="sections").rows, context("Processing"))
		self.assertEqual(
			titles(run),
			[
				("done", "Read 3 pages"),
				("warn", "Improved 2 pages"),
				("done", "Split into 2 sections"),
				("running", "Tagging sections"),
				("pending", "Build the wiki"),
			],
		)

	def test_reading_pages_counts_up(self):
		log = Log().add("parse.start").add("parse.page", {"page_no": 1, "total": 180, "composite": 0.9})
		[run] = fold(log.rows, context("Processing"))
		self.assertEqual(run["steps"][0]["progress"], {"done": 1, "total": 180})
		self.assertEqual(
			titles(run),
			[
				("running", "Reading pages"),
				("pending", "Improve the pages"),
				("pending", "Split into sections"),
				("pending", "Tag sections"),
				("pending", "Build the wiki"),
			],
		)

	def test_pending_tags_step_is_omitted_without_a_page_tag_filter(self):
		log = Log().add("parse.start").add("parse.page", {"page_no": 1, "total": 10, "composite": 0.9})
		[run] = fold(log.rows, context("Processing", has_tag_filter=False))
		self.assertEqual([step["status"] for step in run["steps"]], ["running"] + ["pending"] * 3)

	def test_tags_progress_and_skipped_events(self):
		log = Log().import_run(until="sections")
		log.add("tags.start", {"sections": 40}, stage="tag")
		log.add("tags.progress", {"done": 20, "total": 40}, stage="tag")
		[running] = fold(log.rows, context("Processing"))
		self.assertEqual(running["steps"][3]["title"], "Tagging sections")
		self.assertEqual(running["steps"][3]["progress"], {"done": 20, "total": 40})

		skipped = Log().add("parse.start").add("parse.page", {"page_no": 1, "total": 1, "composite": 0.95})
		skipped.add("remediate.skipped", level="warn").add("sections.done", {"sections": 1})
		skipped.add("tags.skipped", {"reason": "no_model"}, stage="tag", level="warn")
		skipped.add("build.done", {})
		[done] = fold(skipped.rows, context())
		self.assertEqual(titles(done)[3], ("warn", "Did not tag sections"))
		self.assertEqual(done["steps"][3]["note"], "No AI model is set up, so sections were not tagged.")

	def test_a_failed_import_puts_the_error_on_the_step_that_stopped(self):
		log = (
			Log()
			.import_run(until="build")
			.add("import.error", {"error": "The wiki space exists."}, level="error")
		)
		[run] = fold(log.rows, context("Failed"))
		build = run["steps"][-1]
		self.assertEqual((build["status"], build["title"]), ("error", "Could not build the wiki"))
		self.assertEqual(build["error"], "The wiki space exists.")
		self.assertTrue(build["retry"])

	def test_a_stalled_job_error_joins_the_import_run(self):
		log = Log().import_run(until="read").add("import.error", {"error": "The job stopped."}, run=None)
		[run] = fold(log.rows, context("Failed"))
		self.assertEqual(titles(run)[1], ("error", "Could not improve the pages"))

	def test_a_cancelled_import_is_no_failure(self):
		log = Log().import_run(until="read").add("import.cancel", run=None, owner="ann@example.com")
		[run, cancel] = fold(log.rows, context("Failed"))
		self.assertEqual(titles(run), [("done", "Read 3 pages"), ("warn", "Improving pages")])
		self.assertEqual((cancel["title"], cancel["by"]), ("Cancelled the import", "ANN@EXAMPLE.COM"))
		self.assertFalse(any(step.get("retry") for step in run["steps"] + cancel["steps"]))

	def test_no_model_key_is_a_warning_not_an_error(self):
		log = Log().add("parse.start").add("parse.page", {"page_no": 1, "total": 1, "composite": 0.95})
		log.add("remediate.skipped", level="warn").add("sections.done", {"sections": 1})
		log.add("build.done", {})
		[run] = fold(log.rows, context())
		self.assertEqual(titles(run)[1], ("warn", "Did not improve the pages"))

	def test_a_second_import_run_says_again(self):
		log = Log().import_run(run="r1").add("import.retry", run=None).import_run(run="r2")
		runs = fold(log.rows, context())
		self.assertEqual([run["title"] for run in runs], ["Imported the PDF", "Imported the PDF again"])

	def test_a_resumed_import_shows_cached_steps_and_remaining_progress(self):
		log = Log().add("parse.start", {"resumed": True}, run="r2")
		log.add("parse.cached", {"pages": 398}, run="r2")
		log.add("remediate.start", {"pages": 218, "cached": 180, "total": 398}, run="r2", stage="remediate")
		log.add(
			"remediate.page",
			{"page_no": 181, "total": 218, "adopted": True, "before": 0.7, "after": 0.92},
			run="r2",
			stage="remediate",
		)
		[run] = fold(log.rows, context("Processing"))
		self.assertEqual(run["title"], "Continued the import")
		self.assertEqual(
			titles(run),
			[
				("done", "Reused 398 pages"),
				("running", "Improving remaining pages"),
				("pending", "Split into sections"),
				("pending", "Tag sections"),
				("pending", "Build the wiki"),
			],
		)
		self.assertEqual(run["steps"][0]["summary"], "Kept from earlier run")
		self.assertEqual(run["steps"][1]["progress"], {"done": 1, "total": 218})
		self.assertEqual(run["steps"][1]["summary"], "180 of 398 pages reused from earlier")

	def test_a_resumed_import_reusing_all_prior_stages_before_build(self):
		log = Log().add("parse.start", {"resumed": True}, run="r2")
		log.add("parse.cached", {"pages": 3}, run="r2")
		log.add("remediate.cached", {"pages": 3, "adopted": 2}, run="r2", stage="remediate")
		log.add("sections.cached", {"sections": 4, "top_level": 2}, run="r2")
		log.add("tags.cached", {"sections": 4}, run="r2", stage="tag")
		log.add("parse.done", {"pages": 3, "sections": 4}, run="r2")
		log.add("build.done", {"pages": 4, "groups": 2}, run="r2", stage="generate")
		[run] = fold(log.rows, context())
		self.assertEqual(run["title"], "Continued the import")
		self.assertEqual(
			titles(run),
			[
				("done", "Reused 3 pages"),
				("done", "Reused improved pages"),
				("done", "Reused 4 sections"),
				("done", "Reused section tags"),
				("done", "Built the wiki"),
			],
		)
		text = json.dumps(run, default=str)
		for word in ("vlm", "baseline", "dual-pass", "Δ"):
			self.assertNotIn(word, text)

	def test_a_resumed_read_stage_tracks_remaining_pages(self):
		log = Log().add("parse.start", {"resumed": True, "cached": 2, "total": 5, "remaining": 3}, run="r2")
		log.add("parse.page", {"page_no": 3, "total": 5, "kind": "text", "composite": 0.95}, run="r2")
		[run] = fold(log.rows, context("Processing"))
		self.assertEqual(run["steps"][0]["title"], "Reading remaining pages")
		self.assertEqual(run["steps"][0]["progress"], {"done": 1, "total": 3})
		self.assertEqual(run["steps"][0]["summary"], "2 of 5 pages reused from earlier")


class TestOtherRuns(unittest.TestCase):
	def test_review_actions_group_until_another_run_starts(self):
		log = Log().import_run()
		log.add(
			"review.fixed",
			{"title": "Table lost its header", "outcome": "Repaired", "where": "Intro"},
			run=None,
		)
		log.add("review.fine", {"title": "No type", "where": "Contents"}, run=None, owner="ana")
		log.add("review.fix_all", {"spots": 2}, run="f1")
		log.add("review.fixed", {"title": "Heading", "outcome": "Fixed"}, run="f1")
		log.add("review.error", {"issue_id": "x", "error": "Model timed out"}, run="f1", level="error")
		log.add("review.fix_all_done", {"fixed": 1, "spots": 2}, run="f1")
		log.add("review.undo", {"title": "Heading"}, run=None)
		log.add("publish", {"pages": 2}, run=None)
		runs = fold(log.rows, context())
		self.assertEqual(
			[run["title"] for run in runs],
			["Imported the PDF", "Reviewed spots", "Ran Auto-fix", "Reviewed spots", "Published the wiki"],
		)
		review = runs[1]
		self.assertEqual(titles(review), [("done", "Table lost its header"), ("done", "No type")])
		self.assertEqual(review["steps"][0]["summary"], "Repaired · Intro")
		self.assertEqual(review["steps"][1]["summary"], "Marked as fine · Contents")
		self.assertEqual(titles(runs[2]), [("done", "Heading"), ("error", "Could not fix a spot")])
		self.assertEqual(runs[3]["steps"][0]["summary"], "Undid the fix")
		self.assertEqual(runs[4]["steps"][0]["summary"], "Readers can see 2 pages")

	def test_steps_that_did_work_say_how_long_it_took(self):
		log = Log().add("review.fixed", {"title": "Heading", "outcome": "Fixed"}, run=None)
		log.add("review.fix_all", {"spots": 2}, run="f1", minutes=10)
		log.add("review.fixed", {"title": "Table", "outcome": "Fixed"}, run="f1", minutes=13)
		log.add("review.fixed", {"title": "List", "outcome": "Fixed"}, run="f1", minutes=14)
		log.add("publish", {"pages": 2, "started": str(START + timedelta(minutes=19))}, run=None, minutes=20)
		review, fix_all, publish = fold(log.rows, context())
		self.assertNotIn("end", review["steps"][0])
		self.assertEqual(
			[(step["start"], step["end"]) for step in fix_all["steps"]],
			[
				(START + timedelta(minutes=10), START + timedelta(minutes=13)),
				(START + timedelta(minutes=13), START + timedelta(minutes=14)),
			],
		)
		[step] = publish["steps"]
		self.assertEqual(
			(step["start"], step["end"]), (str(START + timedelta(minutes=19)), START + timedelta(minutes=20))
		)

	def test_the_owner_is_named_when_it_is_someone_else(self):
		log = Log().add("assistant", {"wiki_document": "w1"}, run=None, owner="ana", message="Renamed a page")
		[run] = fold(log.rows, context())
		self.assertEqual((run["title"], run["by"]), ("Assistant edit", "ANA"))
		self.assertEqual(run["steps"][0]["title"], "Renamed a page")

	def test_a_change_to_many_pages_joins_the_other_assistant_edits(self):
		log = Log()
		log.add("assistant", {"chat": "c1"}, run=None, message="Created the page 'Fees'")
		log.add("bulk_edit", {"chat": "c1"}, run=None, message="Moved 2 pages under 'Fees'")
		[run] = fold(log.rows, context())
		self.assertEqual(run["title"], "Assistant edits")
		self.assertEqual([step["title"] for step in run["steps"]][1], "Moved 2 pages under 'Fees'")
		self.assertEqual([step["chat"] for step in run["steps"]], ["c1", "c1"])

	def test_changes_by_hand_make_one_run_per_person(self):
		log = Log()
		log.add("wiki.edit", {"wiki_document": "w1"}, run=None, message="Renamed 'Fee' to 'Fees'")
		log.add("wiki.edit", {"wiki_document": "w2"}, run=None, message="Edited 'Hostel'")
		log.add("wiki.edit", {"wiki_document": "w1"}, run=None, message="Edited 'Fees'", owner="ana")
		runs = fold(log.rows, context())
		self.assertEqual(
			[(run["title"], run["by"]) for run in runs],
			[("Edited the wiki", "You"), ("Edited the wiki", "ANA")],
		)
		self.assertEqual(titles(runs[0]), [("done", "Renamed 'Fee' to 'Fees'"), ("done", "Edited 'Hostel'")])

	def test_fix_all_shows_progress_while_it_runs(self):
		log = Log().add("review.fix_all", {"spots": 3}, run="f1", stage="review")
		log.add("review.fixed", {"title": "Heading", "outcome": "Fixed"}, run="f1")
		[run] = fold(log.rows, context(fixing=True))
		self.assertEqual(run["steps"][-1]["progress"], {"done": 1, "total": 3})

	def test_a_stale_vision_pass_without_an_end_reads_as_stopped(self):
		log = Log().add("vision.start", {"pages": 2}, run="v1", stage="review", minutes=0)
		[run] = fold(log.rows, context())
		self.assertEqual(titles(run), [("warn", "Reading pages again")])
		self.assertEqual(run["steps"][0]["note"], "This step stopped before it finished.")

	def test_entries_before_events_fold_into_earlier_activity(self):
		log = Log()
		for stage, level, message in [
			("parse", "info", "Starting parse"),
			("parse", "info", "Page 1/1 (text)"),
			("remediate", "info", "Page 1 adopted"),
			("generate", "error", "Building the wiki failed."),
			("assistant", "info", "Renamed a page"),
			("assistant", "info", "Renamed another page"),
		]:
			log.rows.append(
				{
					"idx_seq": len(log.rows),
					"level": level,
					"stage": stage,
					"message": message,
					"details": None,
					"creation": START + timedelta(minutes=len(log.rows)),
					"owner": "me",
				}
			)
		[run] = fold(log.rows, context())
		self.assertEqual(run["title"], "Earlier activity")
		self.assertEqual(
			titles(run),
			[
				("done", "Reading pages"),
				("done", "Improving pages"),
				("error", "Building the wiki"),
				("done", "Assistant"),
			],
		)
		self.assertEqual(run["steps"][0]["summary"], "Page 1/1 (text)")
		self.assertEqual(run["steps"][2]["error"], "Building the wiki failed.")
		self.assertEqual(
			[step["end"] and step["end"] - step["start"] for step in run["steps"]],
			[timedelta(minutes=1), timedelta(0), timedelta(0), None],
		)


class TestActivityApi(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("Activity")
		self.addCleanup(_cleanup.delete_project, self.project)
		self.imp = make_import("Activity doc", self.project)
		self.addCleanup(frappe.flags.pop, "wikify_run", None)
		self.addCleanup(_cleanup.delete_import, self.imp)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_log_lines_carry_their_event_and_run(self):
		run = start_run()
		log(self.imp, "info", "parse", "Starting parse", event="parse.start")
		frappe.flags.wikify_run = None
		log(self.imp, "info", "generate", "Published", meta={"pages": 2}, event="publish")
		metas = frappe.get_all("Import Log Entry", {"import": self.imp}, pluck="details", order_by="idx_seq")
		self.assertEqual(
			[json.loads(meta) for meta in metas],
			[
				{"event": "parse.start", "run": run},
				{"pages": 2, "event": "publish"},
			],
		)
		runs = activity_api.get_activity(self.imp)["runs"]
		self.assertEqual([found["title"] for found in runs], ["Imported the PDF", "Published the wiki"])

	def test_a_sequence_is_not_given_twice_before_its_line_is_saved(self):
		first = next_log_seq(self.imp)
		self.assertEqual(next_log_seq(self.imp), first + 1)

	def test_the_sequence_continues_when_the_cache_is_cleared(self):
		log(self.imp, "info", "parse", "First line")
		log(self.imp, "info", "parse", "Second line")
		frappe.cache.delete_value(f"wikify_import_log_seq:{self.imp}")
		saved = frappe.get_all("Import Log Entry", {"import": self.imp}, pluck="idx_seq", order_by="idx_seq")
		self.assertEqual(next_log_seq(self.imp), saved[-1] + 1)

	def test_a_user_without_access_cannot_read_the_activity(self):
		frappe.set_user(make_user("activity-other@example.com"))
		with self.assertRaises(frappe.PermissionError):
			activity_api.get_activity(self.imp)

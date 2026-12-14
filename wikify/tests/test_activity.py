import json
import unittest
from datetime import datetime, timedelta

import frappe
from frappe.tests import IntegrationTestCase

from wikify.api import activity as activity_api
from wikify.engine.activity import Context, fold
from wikify.jobs._util import log, start_run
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
				("running", "Building the wiki"),
			],
		)

	def test_reading_pages_counts_up(self):
		log = Log().add("parse.start").add("parse.page", {"page_no": 1, "total": 180, "composite": 0.9})
		[run] = fold(log.rows, context("Processing"))
		self.assertEqual(run["steps"][0]["progress"], {"done": 1, "total": 180})
		self.assertEqual([step["status"] for step in run["steps"]], ["running"] + ["pending"] * 3)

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

	def test_each_category_change_is_its_own_step(self):
		log = Log().import_run()
		log.add("categories.set", {"filter": "Department", "values": ["Finance"]}, run=None)
		log.add("categories.set", {"filter": "Campus", "values": []}, run=None)
		runs = fold(log.rows, context())
		self.assertEqual([run["title"] for run in runs], ["Imported the PDF", "Changed categories"])
		self.assertEqual(
			[(step["title"], step["summary"]) for step in runs[1]["steps"]],
			[("Changed categories", "Department: Finance"), ("Changed categories", "Campus: Not set")],
		)

	def test_sorting_is_a_step_between_sections_and_the_wiki(self):
		log = Log().import_run(until="build")
		log.add("categorize.start")
		pick = {"filter": "Category", "value": "Hostel", "is_new": True, "page_no": 1, "evidence": "Hostel"}
		log.add("categorize.done", {"picks": [pick], "skipped": [{"filter": "Campus", "value": "East"}]})
		log.add("build.done", {"pages": 2, "groups": 1})
		[run] = fold(log.rows, context())
		self.assertEqual(
			[step["title"] for step in run["steps"]],
			[
				"Read 3 pages",
				"Improved 2 pages",
				"Split into 2 sections",
				"Sorted into categories",
				"Built the wiki",
			],
		)
		step = run["steps"][3]
		self.assertEqual(step["summary"], "1 value, 1 new")
		self.assertEqual(step["detail"]["skipped"], [{"filter": "Campus", "value": "East"}])

	def test_a_sorting_error_is_a_warning_and_the_import_goes_on(self):
		log = Log().import_run(until="build")
		log.add("categorize.start")
		log.add("categorize.error", {"error": "No model key is set up"}, level="warn")
		log.add("build.done", {"pages": 2, "groups": 1})
		[run] = fold(log.rows, context())
		self.assertEqual(
			titles(run)[3:], [("warn", "Could not sort into categories"), ("done", "Built the wiki")]
		)
		self.assertEqual(run["steps"][3]["note"], "No model key is set up. Set the values on the Overview.")

	def test_an_import_from_before_categories_shows_no_sorting_step(self):
		[run] = fold(Log().import_run().rows, context())
		self.assertNotIn("Sorted into categories", [step["title"] for step in run["steps"]])

	def test_a_running_sort_shows_as_running_before_the_build(self):
		log = Log().import_run(until="build").add("categorize.start")
		[run] = fold(log.rows, context("Processing"))
		self.assertEqual(
			titles(run)[3:], [("running", "Sorting into categories"), ("pending", "Build the wiki")]
		)

	def test_suggest_again_is_its_own_run(self):
		log = Log().import_run()
		log.add("categorize.start", run="s1", minutes=40)
		log.add("categorize.done", {"picks": [], "skipped": []}, run="s1", minutes=41)
		runs = fold(log.rows, context(minutes=42))
		self.assertEqual(runs[1]["title"], "Sorted into categories")
		self.assertEqual(titles(runs[1]), [("done", "Sorted into categories")])
		self.assertEqual(runs[1]["steps"][0]["summary"], "0 values")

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

	def test_a_user_without_access_cannot_read_the_activity(self):
		frappe.set_user(make_user("activity-other@example.com"))
		with self.assertRaises(frappe.PermissionError):
			activity_api.get_activity(self.imp)

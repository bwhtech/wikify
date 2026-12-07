from __future__ import annotations

import frappe
from frappe.utils import add_to_date, now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from wikify.jobs._util import import_job_id, log, publish_progress

RUNNING_STATUSES = ("Processing",)
# Running jobs bump `modified` with every progress tick; this grace also covers a just-enqueued job.
STALLED_AFTER_MINUTES = 10
STALLED_ERROR = "The background job stopped before it finished. Retry starts the import again from its PDF."
STALLED_FIELDS = ["name", "stage_progress", "wiki_space"]


def fail_stalled_imports() -> None:
	for row in frappe.get_all(
		"Wikify Import", filters=stalled_filters(), fields=STALLED_FIELDS, limit_page_length=0
	):
		fail_if_stalled(row)


def check_import(import_name: str) -> bool:
	"""Run the same check for one import, so a dead job shows as failed even where the scheduler
	is off. Returns True when the import was marked failed."""
	row = frappe.db.get_value(
		"Wikify Import", {"name": import_name, **stalled_filters()}, STALLED_FIELDS, as_dict=True
	)
	return bool(row) and fail_if_stalled(row)


def stalled_filters() -> dict:
	cutoff = add_to_date(now_datetime(), minutes=-STALLED_AFTER_MINUTES)
	return {"status": ("in", RUNNING_STATUSES), "modified": ("<", cutoff)}


def fail_if_stalled(row) -> bool:
	if is_job_enqueued(import_job_id(row.name)):
		return False
	frappe.db.set_value("Wikify Import", row.name, "error", STALLED_ERROR)
	status = "In Review" if row.wiki_space else "Failed"
	publish_progress(row.name, row.stage_progress, "Background job stopped", status=status)
	log(row.name, "error", "parse", STALLED_ERROR, meta={"error": STALLED_ERROR}, event="import.error")
	return True

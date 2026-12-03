from __future__ import annotations

import frappe
from frappe.utils import get_fullname, now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from wikify.api.permission import assert_readable
from wikify.engine import activity
from wikify.jobs.review import fix_all_job_id


@frappe.whitelist()
def get_activity(import_name: str) -> dict:
	"""What Wikify did to this import, as runs of plain steps, plus the raw log."""
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("read")
	assert_readable(imp.project, imp.source_document)
	entries = frappe.get_all(
		"Import Log Entry",
		filters={"import": import_name},
		fields=["idx_seq", "level", "stage", "message", "details", "creation", "owner"],
		order_by="creation asc, idx_seq asc",
		limit_page_length=0,
	)
	context = activity.Context(
		user=frappe.session.user,
		now=now_datetime(),
		status=imp.status,
		fixing=is_job_enqueued(fix_all_job_id(import_name)),
		full_name=get_fullname,
		type_label=type_labeller(),
	)
	return {
		"stats": stats(imp, entries),
		"runs": activity.fold(entries, context),
		"raw": [
			{key: entry[key] for key in ("creation", "level", "stage", "message")}
			for entry in reversed(entries)
		],
	}


def stats(imp, entries: list[dict]) -> dict:
	source = (
		frappe.db.get_value(
			"Source Document", imp.source_document, ["mean_score", "canonical_mean", "llm_cost"], as_dict=True
		)
		if imp.source_document
		else None
	) or {}
	quality = source.get("canonical_mean")
	if quality is None:
		quality = source.get("mean_score")
	finished = imp.completed_at
	if not finished and imp.status == "Failed" and entries:
		finished = entries[-1]["creation"]
	running = imp.status == "Processing"
	settled = imp.source_document and not running
	return {
		"quality": activity.percent(quality) if settled and quality is not None else None,
		"pages": imp.page_count or None,
		"sections": frappe.db.count("Source Section", {"source_document": imp.source_document})
		if settled
		else None,
		"cost": source.get("llm_cost") or None,
		"started_at": imp.started_at,
		"finished_at": finished,
		"running": running,
	}


def type_labeller():
	labels = dict(frappe.get_all("Section Type", fields=["name", "label"], as_list=True))
	return lambda slug: labels.get(slug) or activity.sentence(slug or "other")

"""Reclassify job (Slice 6) — re-tag a doc's Source Sections with a `section_type`.

Parse/remediate classify eagerly; this job re-runs classification on demand after
manual tree edits (rename/reparent/delete change titles + content groupings, so the
types can shift). It streams per-section log lines over the Overview channel and emits
a `wikify_classify_done` event the SPA listens for to refresh Explore — it does **not**
change the import's persisted status (a doc stays In Review while re-tagging).
"""

from __future__ import annotations

import frappe

from wikify.engine import classify_document
from wikify.jobs._util import log, log_engine_event, project_context, publish_progress, start_run


def enqueue(import_name: str) -> None:
	frappe.enqueue("wikify.jobs.classify.run", queue="long", timeout=1800, import_name=import_name)


def run(import_name: str) -> None:
	imp = frappe.get_doc("Wikify Import", import_name)
	source_document = imp.source_document
	if not source_document:
		return
	start_run()
	try:
		publish_progress(import_name, 0, "Classifying sections")
		log(
			import_name,
			"info",
			"classify",
			f"Classifying sections of {imp.import_title}",
			event="classify.start",
		)

		context = project_context(imp)
		if context:
			log(
				import_name,
				"info",
				"classify",
				f"Using project context ({len(context)} chars)",
				event="parse.context",
			)

		def progress_cb(done: int, total: int, title: str, section_type: str) -> None:
			percent = (done / total * 100) if total else 100
			publish_progress(import_name, percent, f"Classifying section {done}/{total}")
			log_engine_event(
				import_name,
				"classify.section",
				{"title": title, "section_type": section_type, "done": done, "total": total},
			)

		result = classify_document(source_document, progress_cb=progress_cb, project_context=context)

		publish_progress(import_name, 100, f"Classified {result['sections']} sections")
		log_engine_event(import_name, "classify.done", result)
		frappe.publish_realtime(
			"wikify_classify_done",
			{
				"import": import_name,
				"source_document": source_document,
				"by_type": result["by_type"],
			},
		)
	except Exception as error:
		log(
			import_name,
			"error",
			"classify",
			"Reclassification failed, see error logs",
			meta={"error": str(error) or type(error).__name__},
			event="classify.error",
		)
		frappe.publish_realtime(
			"wikify_classify_done", {"import": import_name, "source_document": source_document, "error": True}
		)
		raise

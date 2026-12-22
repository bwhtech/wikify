"""Review background jobs. Previews are never written to the wiki: re-read a page with
the vision model, or let the assistant edit a spot's wiki page; the SPA hears
`wikify_review_preview` and reloads the item. Fix all applies the suggested fixes and
streams `wikify_review_fix_all`."""

from __future__ import annotations

from functools import partial

import frappe
from frappe.utils.background_jobs import is_job_enqueued

from wikify.engine import store
from wikify.engine.remediate import is_target, remediate_pdf
from wikify.engine.reparse import reparse_page
from wikify.jobs._util import log, log_remediated_page, project_context, start_run

PREVIEW_TIMEOUT = 10 * 60


def preview_job_id(page_name: str) -> str:
	return f"review-preview:{page_name}"


def preview(import_name: str, page_no: int, instruction: str = "") -> None:
	imp = frappe.get_doc("Wikify Import", import_name)
	payload = {"import": import_name, "page_no": page_no}
	try:
		pdf_path = store.get_import_pdf_path(imp.source_document)
		if not pdf_path:
			raise ValueError("The source PDF of this import is missing.")
		result = reparse_page(
			imp.source_document,
			pdf_path,
			page_no,
			method="vlm",
			instruction=instruction,
			project_context=project_context(imp),
			adopt=False,
		)
		payload.update(ok=True, composite=result["composite"])
	except Exception as error:
		frappe.db.rollback()
		frappe.log_error(f"Review preview failed for page {page_no} of {import_name}")
		payload.update(ok=False, error=str(error) or type(error).__name__)
	# After commit, so the SPA's reload reads the stored candidate.
	frappe.publish_realtime("wikify_review_preview", payload, user=frappe.session.user, after_commit=True)


def ask_job_id(source_document: str, issue_id: str) -> str:
	return f"review-ask:{source_document}:{issue_id}"


def ask(import_name: str, issue_id: str, instruction: str) -> None:
	"""Run the assistant on the spot's wiki page and keep its edit as a proposal."""
	from wikify.agent.llm import resolve_model
	from wikify.engine.review import ReviewQueue, assist

	imp = frappe.get_doc("Wikify Import", import_name)
	payload = {"import": import_name, "issue_id": issue_id}
	try:
		queue = ReviewQueue(imp.source_document, import_name)
		found = queue.find(issue_id)
		section = found and queue.section_of(found)
		if not section:
			raise ValueError("This spot is no longer on a wiki page.")
		content = assist.propose(
			section.content,
			found,
			instruction,
			resolve_model(project=imp.project),
			project_context(imp),
		)
		assist.save_proposal(imp.source_document, issue_id, section.content, content, instruction)
		payload["ok"] = True
	except Exception as error:
		frappe.log_error(f"Review assistant failed on {issue_id} of {import_name}")
		payload.update(ok=False, error=str(error) or type(error).__name__)
	frappe.publish_realtime("wikify_review_preview", payload, user=frappe.session.user)


FIX_ALL_TIMEOUT = 60 * 60


def fix_all_job_id(import_name: str) -> str:
	return f"review-fix-all:{import_name}"


def fix_all(import_name: str) -> None:
	"""Apply the suggested fix of every open spot, re-reading a page first when that is the
	suggestion. A spot whose fix fails stays open and the error goes to Logs."""
	from wikify.engine.review import ReviewQueue

	imp = frappe.get_doc("Wikify Import", import_name)
	spots = [found["id"] for found in ReviewQueue(imp.source_document, import_name).fixable()]
	fixed = 0
	start_run()
	log(
		import_name,
		"info",
		"review",
		f"Fix all: {len(spots)} spots",
		meta={"spots": len(spots)},
		event="review.fix_all",
	)
	for done, issue_id in enumerate(spots, start=1):
		try:
			fixed += fix_one(imp, issue_id)
		except Exception as error:
			frappe.db.rollback()
			frappe.log_error(f"Fix all failed on {issue_id} of {import_name}")
			log(
				import_name,
				"error",
				"review",
				f"Could not fix {issue_id}: {error}",
				meta={"issue_id": issue_id, "error": str(error) or type(error).__name__},
				event="review.error",
			)
		# Keeps this fix when a later spot fails and rolls back.
		frappe.db.commit()  # nosemgrep
		frappe.publish_realtime(
			"wikify_review_fix_all",
			{"import": import_name, "done": done, "total": len(spots), "fixed": fixed},
			user=frappe.session.user,
		)
	log(
		import_name,
		"info",
		"review",
		f"Fix all finished: {fixed} of {len(spots)} spots fixed",
		meta={"fixed": fixed, "spots": len(spots)},
		event="review.fix_all_done",
	)


def fix_one(imp, issue_id: str) -> bool:
	from wikify.engine.review import ReviewQueue

	queue = ReviewQueue(imp.source_document, imp.name)
	found = queue.find(issue_id)
	option = found and found in queue.open and queue.recommended(found)
	if not option:
		return False
	fix_with(imp, queue, found, option["id"])
	return True


def fix_with(imp, queue, found: dict, suggestion: str) -> dict:
	"""Apply one suggestion and record it, re-reading the page first when that is the suggestion."""
	from wikify.engine.review import ReviewQueue, actions

	if suggestion == "reparse":
		pdf_path = store.get_import_pdf_path(imp.source_document)
		if not pdf_path:
			raise ValueError("The source PDF of this import is missing.")
		reparse_page(
			imp.source_document,
			pdf_path,
			found["target"]["page_no"],
			method="vlm",
			project_context=project_context(imp),
			adopt=False,
		)
		queue = ReviewQueue(imp.source_document, imp.name)
		found = queue.find(found["id"])
		suggestion = "use_candidate"
		if not any(s["id"] == suggestion for s in queue.suggestions(found)):
			raise ValueError("The new reading did not give a version to use.")
	return actions.apply_and_record(queue, found, suggestion)


VISION_TIMEOUT = 60 * 60


def vision_job_id(import_name: str) -> str:
	return f"review-vision:{import_name}"


def enqueue_vision(import_name: str) -> None:
	job_id = vision_job_id(import_name)
	if not is_job_enqueued(job_id):
		frappe.enqueue(
			"wikify.jobs.review.retry_vision",
			queue="long",
			timeout=VISION_TIMEOUT,
			job_id=job_id,
			import_name=import_name,
		)


def retry_vision(import_name: str) -> None:
	"""Run the vision pass again on the pages where it failed. Each new reading waits in
	review, so the wiki and the edits made to it stay as they are."""
	imp = frappe.get_doc("Wikify Import", import_name)
	start_run()
	try:
		pdf_path = store.get_import_pdf_path(imp.source_document)
		if not pdf_path:
			raise ValueError("The source PDF of this import is missing.")
		total = sum(is_target(page, "failed") for page in store.get_pages(imp.source_document))
		log(
			import_name,
			"info",
			"remediate",
			f"Reading {total} pages again with the vision model",
			meta={"pages": total},
			event="vision.start",
		)
		result = remediate_pdf(
			imp.source_document,
			pdf_path,
			scope="failed",
			project_context=project_context(imp),
			page_cb=partial(log_remediated_page, import_name),
			adopt=False,
		)
		failed = sum(is_target(page, "failed") for page in store.get_pages(imp.source_document))
		log(
			import_name,
			"info",
			"remediate",
			f"Read {result['targets'] - failed} of {result['targets']} pages again, ${result['cost']:.4f}",
			meta={"pages": result["targets"], "failed": failed, "cost": result["cost"]},
			event="vision.done",
		)
		frappe.publish_realtime("wikify_vision_done", {"import": import_name}, user=frappe.session.user)
	except Exception as error:
		log(
			import_name,
			"error",
			"remediate",
			"Reading the pages again failed, see error logs",
			meta={"error": str(error) or type(error).__name__},
			event="vision.error",
		)
		frappe.publish_realtime(
			"wikify_vision_done", {"import": import_name, "error": True}, user=frappe.session.user
		)
		raise

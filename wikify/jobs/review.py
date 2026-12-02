"""Review previews, computed in the background and never written to the wiki: re-read a
page with the vision model, or let the assistant edit a spot's wiki page. The SPA hears
`wikify_review_preview` and reloads the item."""

from __future__ import annotations

import frappe

from wikify.engine import store
from wikify.engine.reparse import reparse_page
from wikify.jobs._util import project_context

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

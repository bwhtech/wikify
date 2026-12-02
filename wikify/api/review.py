from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.background_jobs import is_job_enqueued

from wikify.api.permission import assert_readable
from wikify.engine import llm, store
from wikify.engine.review import ReviewQueue, actions
from wikify.jobs._util import import_job_id, log
from wikify.jobs.review import PREVIEW_TIMEOUT, ask_job_id, preview_job_id

MAX_INSTRUCTION = 2000


@frappe.whitelist()
def get_review(import_name: str) -> dict:
	imp = _get_import(import_name, "read")
	return {**ReviewQueue(imp.source_document).overview(), "read_only": imp.status != "In Review"}


@frappe.whitelist()
def get_issue(import_name: str, issue_id: str) -> dict:
	imp = _get_import(import_name, "read")
	detail = ReviewQueue(imp.source_document).detail(issue_id)
	if not detail:
		frappe.throw(_("This item no longer exists. It may have been fixed."), frappe.DoesNotExistError)
	reading = detail["target"]["doctype"] == "Source Page" and is_job_enqueued(
		preview_job_id(detail["target"]["name"])
	)
	return {
		**detail,
		"read_only": imp.status != "In Review",
		"reading": reading,
		"asking": is_job_enqueued(ask_job_id(imp.source_document, issue_id)),
	}


@frappe.whitelist(methods=["POST"])
def accept(import_name: str, issue_id: str) -> dict:
	imp = _get_import(import_name, "write")
	found = _find(ReviewQueue(imp.source_document), issue_id)
	store.add_review_decision(imp.source_document, found, "accepted")
	log(import_name, "info", "review", f"Marked as fine: {_spot(found)}")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def apply(import_name: str, issue_id: str, suggestion: str, value: str = "", fingerprint: str = "") -> dict:
	imp = _get_import(import_name, "write")
	queue = ReviewQueue(imp.source_document, import_name)
	found = _find(queue, issue_id)
	if fingerprint and fingerprint != found["fingerprint"]:
		frappe.throw(_("This page changed since you opened it. Reload to see the latest."))
	result = actions.apply(queue, found, suggestion, value)
	_record_applied(imp.source_document, found, suggestion, result)
	log(import_name, "info", "review", f"Fixed: {_spot(found)}. {result['outcome']}")
	return {"outcome": result["outcome"], "wiki": bool(result.get("wiki_document"))}


@frappe.whitelist(methods=["POST"])
def undo(import_name: str, decision: str) -> dict:
	imp = _get_import(import_name, "write")
	row = frappe.get_doc("Wikify Review Decision", decision)
	if row.source_document != imp.source_document or row.action != "applied" or not row.wiki_document:
		frappe.throw(_("This fix cannot be undone."))
	current = frappe.db.get_value("Wiki Document", row.wiki_document, "content")
	if row.content_after is None or (current or "") != (row.content_after or ""):
		frappe.throw(_("This page changed after the fix."))
	store.set_wiki_content(row.wiki_document, row.content_before or "")
	row.delete(ignore_permissions=True)
	log(import_name, "info", "review", f"Undid the fix: {row.issue_title}")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def ask(import_name: str, issue_id: str, instruction: str) -> dict:
	imp = _get_import(import_name, "write")
	instruction = (instruction or "").strip()[:MAX_INSTRUCTION]
	if not instruction:
		frappe.throw(_("Tell the assistant what to change."))
	_assert_model()
	found = _find(ReviewQueue(imp.source_document), issue_id)
	if not found["target"].get("wiki_document"):
		frappe.throw(_("This spot is not on a wiki page, so the assistant has nothing to edit."))
	job_id = ask_job_id(imp.source_document, issue_id)
	if not is_job_enqueued(job_id):
		frappe.enqueue(
			"wikify.jobs.review.ask",
			queue="long",
			timeout=PREVIEW_TIMEOUT,
			job_id=job_id,
			import_name=import_name,
			issue_id=issue_id,
			instruction=instruction,
		)
	return {"queued": True}


@frappe.whitelist(methods=["POST"])
def preview_reparse(import_name: str, page_no: int, instruction: str = "") -> dict:
	imp = _get_import(import_name, "write")
	_assert_model()
	if is_job_enqueued(import_job_id(import_name)):
		frappe.throw(_("This import is still being processed. Try again once it finishes."))
	page_name = frappe.db.get_value(
		"Source Page", {"source_document": imp.source_document, "page_no": int(page_no)}
	)
	if not page_name:
		frappe.throw(_("Page {0} does not exist in this document.").format(page_no))
	job_id = preview_job_id(page_name)
	if not is_job_enqueued(job_id):
		frappe.enqueue(
			"wikify.jobs.review.preview",
			queue="long",
			timeout=PREVIEW_TIMEOUT,
			job_id=job_id,
			import_name=import_name,
			page_no=int(page_no),
			instruction=(instruction or "").strip()[:MAX_INSTRUCTION],
		)
	return {"queued": True}


@frappe.whitelist(methods=["POST"])
def reopen(import_name: str, issue_id: str) -> dict:
	imp = _get_import(import_name, "write")
	store.reopen_decisions(imp.source_document, issue_id)
	return {"ok": True}


def _get_import(import_name: str, ptype: str):
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission(ptype)
	assert_readable(imp.project, imp.source_document)
	if not imp.source_document:
		frappe.throw(_("Nothing to review yet. The import has not produced a document."))
	if ptype == "write" and imp.status != "In Review":
		frappe.throw(
			_("Only a draft wiki in review can be changed here. Edit a published wiki in the Wiki app.")
		)
	return imp


def _assert_model() -> None:
	if not llm.has_openrouter():
		frappe.throw(_("This needs a model key. Add one in Wikify Settings."))


def _record_applied(source_document: str, found: dict, suggestion: str, result: dict) -> None:
	"""Keep the fingerprint of the content after the fix, so a fix that leaves the signal in
	place still closes the item. Background jobs have not run yet, so their items stay
	open until the signal itself goes."""
	after = ReviewQueue(source_document).find(found["id"])
	fingerprint = after["fingerprint"] if after and suggestion not in actions.BACKGROUND else ""
	store.add_review_decision(
		source_document,
		{**found, "fingerprint": fingerprint},
		"applied",
		suggestion=suggestion,
		outcome=result["outcome"],
		instruction=result.get("instruction"),
		wiki_document=result.get("wiki_document"),
		content_before=result.get("content_before"),
		content_after=result.get("content_after"),
	)


def _spot(found: dict) -> str:
	where = found["target"].get("section") or (
		f"page {found['target']['page_no']}" if found["target"].get("page_no") else "document"
	)
	return f"{found['title']} ({where})"


def _find(queue: ReviewQueue, issue_id: str) -> dict:
	found = queue.find(issue_id)
	if not found:
		frappe.throw(_("This item changed. Reload to see the latest."))
	return found

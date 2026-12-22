from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.background_jobs import is_job_enqueued

from wikify.api.permission import assert_readable, can_edit_wiki_space, can_read_wiki_space
from wikify.engine import llm, store
from wikify.engine.review import ReviewQueue, actions, preview, regions
from wikify.jobs._util import import_job_id, log
from wikify.jobs.review import FIX_ALL_TIMEOUT, PREVIEW_TIMEOUT, ask_job_id, fix_all_job_id, preview_job_id

MAX_INSTRUCTION = 2000


@frappe.whitelist()
def get_review(import_name: str) -> dict:
	imp = get_import_for_review(import_name, "read")
	return {
		**ReviewQueue(imp.source_document).overview(),
		"read_only": _is_read_only(imp),
		"fixing": is_job_enqueued(fix_all_job_id(import_name)),
	}


@frappe.whitelist()
def get_issue(import_name: str, issue_id: str) -> dict:
	imp = get_import_for_review(import_name, "read")
	detail = ReviewQueue(imp.source_document).detail(issue_id)
	if not detail:
		frappe.throw(_("This item no longer exists. It may have been fixed."), frappe.DoesNotExistError)
	reading = detail["target"]["doctype"] == "Source Page" and is_job_enqueued(
		preview_job_id(detail["target"]["name"])
	)
	return {
		**detail,
		"read_only": _is_read_only(imp),
		"reading": reading,
		"asking": is_job_enqueued(ask_job_id(imp.source_document, issue_id)),
		"regions": _regions(imp.source_document, detail),
	}


def _regions(source_document: str, issue: dict) -> list[dict]:
	# An outline is a nicety; a PDF the parser cannot reopen must not break the spot.
	try:
		return regions.for_issue(store.get_import_pdf_path(source_document), issue)
	except Exception:
		frappe.log_error(f"Could not find regions for {issue['id']}")
		return []


@frappe.whitelist()
def preview_fix(import_name: str, issue_id: str, suggestion: str = "") -> dict:
	"""The wiki page as it would read with the fix, changed blocks marked. Writes nothing.
	With no `suggestion`, previews the recommended fix."""
	imp = get_import_for_review(import_name, "read")
	queue = ReviewQueue(imp.source_document, import_name)
	found = _find(queue, issue_id)
	if suggestion:
		option = next((s for s in queue.suggestions(found) if s["id"] == suggestion), None)
	else:
		option = queue.recommended(found)
	section = queue.section_of(found)
	if not option or not option["make"] or not section:
		return {"previewable": False}
	return {
		"previewable": True,
		"suggestion": option["id"],
		"wiki_document": section.wiki_document,
		"title": frappe.db.get_value("Wiki Document", section.wiki_document, "title"),
		"html": preview.preview_html(section.content, option["make"]()),
	}


@frappe.whitelist(methods=["POST"])
def accept(import_name: str, issue_id: str) -> dict:
	imp = get_import_for_review(import_name, "write")
	found = _find(ReviewQueue(imp.source_document), issue_id)
	store.add_review_decision(imp.source_document, found, "accepted")
	log(
		import_name,
		"info",
		"review",
		f"Marked as fine: {actions.describe(found)}",
		meta={"issue_id": found["id"], "title": found["title"], "where": actions.where(found)},
		event="review.fine",
	)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def apply(import_name: str, issue_id: str, suggestion: str, fingerprint: str = "") -> dict:
	imp = get_import_for_review(import_name, "write")
	queue = ReviewQueue(imp.source_document, import_name)
	found = _find(queue, issue_id)
	if fingerprint and fingerprint != found["fingerprint"]:
		frappe.throw(_("This page changed since you opened it. Reload to see the latest."))
	result = actions.apply_and_record(queue, found, suggestion)
	return {
		"outcome": result["outcome"],
		"wiki": bool(result.get("wiki_document")),
		"decision": result["decision"],
	}


@frappe.whitelist(methods=["POST"])
def fix_all(import_name: str) -> dict:
	imp = get_import_for_review(import_name, "write")
	count = len(ReviewQueue(imp.source_document).fixable())
	if not count:
		frappe.throw(_("No open spot has a fix to run."))
	job_id = fix_all_job_id(import_name)
	if not is_job_enqueued(job_id):
		frappe.enqueue(
			"wikify.jobs.review.fix_all",
			queue="long",
			timeout=FIX_ALL_TIMEOUT,
			job_id=job_id,
			import_name=import_name,
		)
	return {"queued": True, "count": count}


@frappe.whitelist(methods=["POST"])
def undo(import_name: str, decision: str) -> dict:
	imp = get_import_for_review(import_name, "write")
	row = frappe.get_doc("Wikify Review Decision", decision)
	if row.source_document != imp.source_document or row.action != "applied" or not row.wiki_document:
		frappe.throw(_("This fix cannot be undone."))
	current = frappe.db.get_value("Wiki Document", row.wiki_document, "content")
	if row.content_after is None or (current or "") != (row.content_after or ""):
		frappe.throw(_("This page changed after the fix."))
	store.set_wiki_content(row.wiki_document, row.content_before or "")
	row.delete(ignore_permissions=True)
	log(
		import_name,
		"info",
		"review",
		f"Undid the fix: {row.issue_title}",
		meta={"issue_id": row.issue_id, "title": row.issue_title},
		event="review.undo",
	)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def ask(import_name: str, issue_id: str, instruction: str) -> dict:
	imp = get_import_for_review(import_name, "write")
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
	imp = get_import_for_review(import_name, "write")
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
	imp = get_import_for_review(import_name, "write")
	store.reopen_decisions(imp.source_document, issue_id)
	return {"ok": True}


def _is_read_only(imp) -> bool:
	return imp.status != "In Review" or not imp.has_permission("write") or not _can_edit_wiki(imp)


def _can_edit_wiki(imp) -> bool:
	return not imp.wiki_space or can_edit_wiki_space(imp.wiki_space)


def get_import_for_review(import_name: str, ptype: str):
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission(ptype)
	assert_readable(imp.project, imp.source_document)
	if imp.wiki_space and not can_read_wiki_space(imp.wiki_space):
		frappe.throw(_("You are not allowed to read this wiki."), frappe.PermissionError)
	if ptype == "write" and not _can_edit_wiki(imp):
		frappe.throw(_("You are not allowed to change this wiki."), frappe.PermissionError)
	if not imp.source_document:
		frappe.throw(_("Nothing to review yet. The import has not produced a document."))
	if ptype == "write" and imp.status != "In Review":
		frappe.throw(
			_("Only a draft wiki in review can be changed here. Edit a published wiki in the Wiki app.")
		)
	return imp


def _assert_model() -> None:
	if not llm.has_openrouter():
		frappe.throw(_("This needs a model key. A Wikify Admin can add one in Wikify Settings."))


def _find(queue: ReviewQueue, issue_id: str) -> dict:
	found = queue.find(issue_id)
	if not found:
		frappe.throw(_("This item changed. Reload to see the latest."))
	return found

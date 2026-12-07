"""Apply a review suggestion. A fix that edits the wiki writes the page and returns its
content before and after; the rest set metadata or start a job."""

from __future__ import annotations

import frappe
from frappe import _

from wikify.engine import store
from wikify.engine.review import assist


def apply_and_record(queue, issue: dict, suggestion_id: str, value: str = "") -> dict:
	"""Apply the fix, store the decision and add a line to Logs."""
	from wikify.jobs._util import log

	result = apply(queue, issue, suggestion_id, value)
	result["decision"] = record(queue.source_document, issue, suggestion_id, result)
	log(
		queue.import_name,
		"info",
		"review",
		f"Fixed: {describe(issue)}. {result['outcome']}",
		meta={
			"issue_id": issue["id"],
			"title": issue["title"],
			"where": where(issue),
			"outcome": result["outcome"],
		},
		event="review.fixed",
	)
	return result


def apply(queue, issue: dict, suggestion_id: str, value: str = "") -> dict:
	"""Run one suggestion on a fresh `issue` from `queue`. Returns `{outcome, ...}`."""
	option = next((s for s in queue.suggestions(issue) if s["id"] == suggestion_id), None)
	if not option:
		frappe.throw(_("That fix is not offered for this item any more. Reload to see the latest."))
	if option["make"]:
		return write(queue, issue, option)
	if suggestion_id not in ACTIONS:
		frappe.throw(_("Re-read the page first, then apply the new version."))
	return ACTIONS[suggestion_id](queue, issue, value)


def write(queue, issue: dict, option: dict) -> dict:
	section = queue.section_of(issue)
	before, after = section.content, option["make"]()
	if after == before:
		frappe.throw(_("This fix would not change the wiki page."))
	after = store.set_wiki_content(section.wiki_document, after)
	assist.clear_proposal(queue.source_document, issue["id"])
	return {
		"outcome": option["outcome"],
		"instruction": option["instruction"],
		"wiki_document": section.wiki_document,
		"content_before": before,
		"content_after": after,
	}


def record(source_document: str, issue: dict, suggestion: str, result: dict) -> str:
	"""Keep the fingerprint of the content after the fix, so a fix that leaves the signal in
	place still closes the item. Background jobs have not run yet, so their items stay
	open until the signal itself goes."""
	from wikify.engine.review.queue import ReviewQueue

	after = ReviewQueue(source_document).find(issue["id"])
	fingerprint = after["fingerprint"] if after and suggestion not in BACKGROUND else ""
	return store.add_review_decision(
		source_document,
		{**issue, "fingerprint": fingerprint},
		"applied",
		suggestion=suggestion,
		outcome=result["outcome"],
		instruction=result.get("instruction"),
		wiki_document=result.get("wiki_document"),
		content_before=result.get("content_before"),
		content_after=result.get("content_after"),
	)


def describe(issue: dict) -> str:
	return f"{issue['title']} ({where(issue)})"


def where(issue: dict) -> str:
	target = issue["target"]
	return target.get("section") or (f"page {target['page_no']}" if target.get("page_no") else "document")


def set_type(queue, issue: dict, value: str) -> dict:
	if value not in queue.taxonomy:
		frappe.throw(_("Choose one of the section types."))
	store.set_section_type(issue["target"]["name"], value)
	return {"outcome": f"Set the type to {value}"}


def reclassify(queue, issue: dict, value: str) -> dict:
	from wikify.jobs import classify

	classify.enqueue(queue.import_name)
	return {"outcome": "Queued classification for every section"}


def retry_vision(queue, issue: dict, value: str) -> dict:
	from wikify.jobs import review

	review.enqueue_vision(queue.import_name)
	return {"outcome": "Queued the vision pass for the failed pages"}


BACKGROUND = {"reclassify", "retry_vision"}

ACTIONS = {
	"set_type": set_type,
	"reclassify": reclassify,
	"retry_vision": retry_vision,
}

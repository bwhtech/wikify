"""Apply a review suggestion. A fix that edits the wiki writes the page and returns its
content before and after; the rest set metadata or start a job."""

from __future__ import annotations

import frappe
from frappe import _

from wikify.engine import store
from wikify.engine.review import assist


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


def set_type(queue, issue: dict, value: str) -> dict:
	if value not in queue.taxonomy:
		frappe.throw(_("Choose one of the section types."))
	store.set_section_type(issue["target"]["name"], value)
	return {"outcome": f"Set the type to {value}"}


def reclassify(queue, issue: dict, value: str) -> dict:
	from wikify.api.imports import reclassify as start_reclassify

	start_reclassify(queue.import_name)
	return {"outcome": "Queued classification for every section"}


BACKGROUND = {"reclassify"}

ACTIONS = {
	"set_type": set_type,
	"reclassify": reclassify,
}

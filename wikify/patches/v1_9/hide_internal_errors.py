"""Older versions stored tracebacks and raw exception text where every reader could see them."""

import json
import re

import frappe

HIDDEN = "An error stopped this step. Ask an admin for the details."
# A server path (but not a URL), or the OpenRouter key in a refused request header.
INTERNAL = re.compile(r"(?<![\w:/.])\.{0,2}/[\w.@-]+/|Bearer ")
NOTE_FIELDS = ("notes", "remediation_notes", "preview_notes")


def execute() -> None:
	move_tracebacks()
	clean_log_entries()
	clean_page_notes()


def move_tracebacks() -> None:
	imports = frappe.qb.DocType("Wikify Import")
	(
		frappe.qb.update(imports)
		.set(imports.traceback, imports.error)
		.set(imports.error, HIDDEN)
		.where(imports.error.like("%Traceback (most recent call last)%"))
	).run()


def clean_log_entries() -> None:
	entries = frappe.get_all(
		"Import Log Entry",
		filters={"details": ["like", '%"error"%']},
		fields=["name", "message", "details"],
	)
	for entry in entries:
		details = json.loads(entry.details)
		error = str(details.get("error") or "")
		if not INTERNAL.search(error):
			continue
		message = (entry.message or "").replace(error, HIDDEN)
		details["error"] = HIDDEN
		frappe.db.set_value(
			"Import Log Entry",
			entry.name,
			{"message": message, "details": json.dumps(details)},
			update_modified=False,
		)


def clean_page_notes() -> None:
	for field in NOTE_FIELDS:
		pages = frappe.get_all("Source Page", filters={field: ["like", "%failed: %"]}, fields=["name", field])
		for page in pages:
			notes = clean_note(page[field])
			if notes != page[field]:
				frappe.db.set_value("Source Page", page.name, field, notes, update_modified=False)


def clean_note(notes: str) -> str:
	return "; ".join(clean_part(part) for part in notes.split("; "))


def clean_part(part: str) -> str:
	"""Keep `vlm failed:` and the like, because the review finds failed pages by it."""
	# The judge writes about the page, and a page can show a path.
	if part.startswith("judge: ") or not INTERNAL.search(part):
		return part
	step, separator, _error = part.partition("failed: ")
	return f"{step}{separator}{HIDDEN}" if separator else HIDDEN

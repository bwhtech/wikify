"""The documents of one project, for the document list."""

from __future__ import annotations

import frappe
from frappe import _

DOCTYPE = "Wikify Import"
FIELDS = [
	"name",
	"import_title",
	"thumbnail",
	"status",
	"stage_progress",
	"stage_key",
	"started_at",
	"page_count",
	"modified",
]
# The names on the badges. An import is stored as Processing before its job starts too.
STATUS_FILTERS = {
	"Queued": {"status": "Processing", "started_at": ["is", "not set"]},
	"Processing": {"status": "Processing", "started_at": ["is", "set"]},
	"In Review": {"status": "In Review"},
	"Published": {"status": "Published"},
	"Failed": {"status": "Failed", "stage_key": ["!=", "cancelled"]},
	"Cancelled": {"status": "Failed", "stage_key": "cancelled"},
}


def list_documents(project: str, search: str, status: str, limit: int) -> dict:
	in_project = {"project": project}
	filters = in_project | status_filter(status) | title_filter(search)
	total = count(filters)
	return {
		"rows": frappe.get_list(
			DOCTYPE,
			filters=filters,
			fields=FIELDS,
			order_by="modified desc, name desc",
			limit=limit,
		),
		"total": total,
		"project_total": total if filters == in_project else count(in_project),
	}


def status_filter(status: str) -> dict:
	if not status:
		return {}
	if status not in STATUS_FILTERS:
		frappe.throw(_("Unknown status: {0}").format(status))
	return STATUS_FILTERS[status]


def title_filter(search: str) -> dict:
	search = search.strip()
	return {"import_title": ["like", f"%{escape_wildcards(search)}%"]} if search else {}


def escape_wildcards(text: str) -> str:
	return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def count(filters: dict) -> int:
	return frappe.get_list(DOCTYPE, filters=filters, fields=[{"COUNT": "*", "as": "total"}], order_by=None)[
		0
	].total

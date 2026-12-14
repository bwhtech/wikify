from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.background_jobs import is_job_enqueued

from wikify import categories
from wikify.api.permission import assert_readable
from wikify.jobs import categorize
from wikify.jobs._util import log

FILTER_FIELDS = [
	"name",
	"label",
	"plural_label",
	"icon",
	"description",
	"ai_can_add",
	"allow_multiple",
	"show_in_list",
	"show_in_numbers",
	"empty_label",
	"sort_order",
]


@frappe.whitelist()
def get_filters() -> list[dict]:
	"""Every filter by `sort_order`, each with its values."""
	filters = frappe.get_list("Wikify Filter", fields=FILTER_FIELDS, order_by="sort_order asc, label asc")
	values = frappe.get_list(
		"Wikify Category",
		fields=["name", "label", "filter", "added_by", "needs_review", "created_from"],
		order_by="label asc",
		limit=0,
	)
	for row in filters:
		row["values"] = [value for value in values if value.filter == row.name]
	return filters


@frappe.whitelist()
def get_import_values(import_name: str) -> dict:
	"""The import's effective values per filter, and where each filter's values came from."""
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("read")
	assert_readable(imp.project, imp.source_document)
	links = categories.effective_values([import_name])[import_name]
	labels = dict(
		frappe.get_all(
			"Wikify Category",
			filters={"name": ["in", [link["category"] for rows in links.values() for link in rows]]},
			fields=["name", "label"],
			as_list=1,
		)
	)
	can_write = imp.has_permission("write")
	return {
		"can_write": can_write,
		"can_suggest": bool(can_write and imp.source_document and imp.status != "Processing"),
		"sorting": is_job_enqueued(categorize.job_id(import_name)),
		"project_name": imp.project_name,
		"filters": {name: describe(rows, labels) for name, rows in links.items()},
	}


def describe(rows: list[dict], labels: dict[str, str]) -> dict:
	if rows[0].get("inherited"):
		source = "project"
	elif rows[0]["added_by"] == "Wikify":
		source = "wikify"
	else:
		source = "user"
	return {
		"values": [row["category"] for row in rows],
		"source": source,
		"picks": [
			{"label": labels.get(row["category"]), "page_no": row["page_no"], "evidence": row["evidence"]}
			for row in rows
			if row["evidence"]
		],
	}


@frappe.whitelist(methods=["POST"])
def suggest_again(import_name: str) -> None:
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("write")
	if imp.status == "Processing" or not imp.source_document:
		frappe.throw(_("Wikify sorts the document after it reads it."))
	categorize.enqueue(import_name)


@frappe.whitelist(methods=["POST"])
def set_values(doctype: str, name: str, filter: str, values: list[str]) -> list[str]:
	if doctype not in categories.OWNER_DOCTYPES:
		frappe.throw(_("Categories can be set only on a project or an import."))
	frappe.has_permission(doctype, "write", name, throw=True)
	stored = categories.set_values(doctype, name, filter, values)
	if doctype == "Wikify Import":
		log_change(name, filter, values)
	return stored


def log_change(import_name: str, filter_name: str, values: list[str]) -> None:
	labels = [frappe.db.get_value("Wikify Category", value, "label") for value in values]
	summary = ", ".join(labels) or _("none")
	log(
		import_name,
		"info",
		"categories",
		f"Set {filter_name} to {summary}",
		meta={"filter": filter_name, "values": labels},
		event="categories.set",
	)

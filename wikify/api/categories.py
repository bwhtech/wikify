from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import get_fullname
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


ADMIN = "System Manager"
LINK = "Wikify Category Link"
EDITABLE_FILTER_FIELDS = [field for field in FILTER_FIELDS if field not in ("name", "sort_order")]


@frappe.whitelist()
def get_filters(with_counts: bool = False) -> list[dict]:
	"""Every filter by `sort_order`, each with its values. Labels are not private, so any
	signed-in user may read them. `with_counts` adds admin-only document counts."""
	if with_counts:
		frappe.only_for(ADMIN)
	filters = frappe.get_all("Wikify Filter", fields=FILTER_FIELDS, order_by="sort_order asc, label asc")
	values = frappe.get_all(
		"Wikify Category",
		fields=["name", "label", "filter", "added_by", "needs_review", "created_from"],
		order_by="label asc",
	)
	if with_counts:
		add_counts(values)
	for row in filters:
		row["values"] = [value for value in values if value.filter == row.name]
	return filters


def add_counts(values: list[dict]) -> None:
	counts = document_counts()
	titles = dict(
		frappe.get_all(
			"Wikify Import",
			filters={"name": ["in", [value.created_from for value in values if value.created_from]]},
			fields=["name", "import_title"],
			as_list=1,
		)
	)
	owners = dict(
		frappe.get_all(
			"Wikify Category",
			filters={"name": ["in", [value.name for value in values]]},
			fields=["name", "owner"],
			as_list=1,
		)
	)
	for value in values:
		value["documents"] = counts.get(value.name, 0)
		value["created_from_title"] = titles.get(value.created_from)
		value["added_by_name"] = get_fullname(owners.get(value.name))


def document_counts() -> dict[str, int]:
	"""Imports whose effective values include each value: their own rows, plus the rows of
	their project for filters where they have none."""
	rows = frappe.db.sql(
		"""
		select category, count(distinct parent) from `tabWikify Category Link`
		where parenttype = 'Wikify Import'
		group by category
		union all
		select project_link.category, count(distinct imp.name)
		from `tabWikify Category Link` project_link
		join `tabWikify Import` imp on imp.project = project_link.parent
		where project_link.parenttype = 'Wikify Project'
			and not exists (
				select 1 from `tabWikify Category Link` own
				where own.parenttype = 'Wikify Import' and own.parent = imp.name
					and own.filter = project_link.filter
			)
		group by project_link.category
		"""
	)
	counts = {}
	for category, count in rows:
		counts[category] = counts.get(category, 0) + count
	return counts


@frappe.whitelist(methods=["POST"])
def keep(category: str) -> None:
	frappe.only_for(ADMIN)
	value = frappe.get_doc("Wikify Category", category)
	value.needs_review = 0
	value.save()


@frappe.whitelist(methods=["POST"])
def keep_all() -> int:
	frappe.only_for(ADMIN)
	names = frappe.get_all("Wikify Category", filters={"needs_review": 1}, pluck="name")
	for name in names:
		keep(name)
	return len(names)


@frappe.whitelist(methods=["POST"])
def rename(category: str, label: str) -> None:
	frappe.only_for(ADMIN)
	value = frappe.get_doc("Wikify Category", category)
	value.label = label
	value.save()


@frappe.whitelist(methods=["POST"])
def merge(category: str, into: str) -> None:
	"""Point every link to `category` at `into`, drop the duplicates, then delete `category`."""
	frappe.only_for(ADMIN)
	source = frappe.get_doc("Wikify Category", category)
	target = frappe.get_doc("Wikify Category", into)
	if source.name == target.name or source.filter != target.filter:
		frappe.throw(_("Merge into another value of {0}.").format(frappe.bold(source.filter)))
	have_target = frappe.get_all(LINK, filters={"category": target.name}, pluck="parent")
	if have_target:
		frappe.db.delete(LINK, {"category": source.name, "parent": ["in", have_target]})
	frappe.db.set_value(LINK, {"category": source.name}, "category", target.name)
	source.delete()


@frappe.whitelist(methods=["POST"])
def remove(category: str) -> None:
	"""Take the value off every project and import, then delete it. The documents stay."""
	frappe.only_for(ADMIN)
	value = frappe.get_doc("Wikify Category", category)
	frappe.db.delete(LINK, {"category": value.name})
	value.delete()


@frappe.whitelist(methods=["POST"])
def save_filter(name: str | None = None, values: dict | None = None) -> str:
	"""Create a filter when `name` is empty, otherwise update it. A new label renames it."""
	frappe.only_for(ADMIN)
	fields = {key: value for key, value in (values or {}).items() if key in EDITABLE_FILTER_FIELDS}
	if not name:
		last = max(frappe.get_all("Wikify Filter", pluck="sort_order"), default=0) or 0
		return frappe.get_doc({"doctype": "Wikify Filter", "sort_order": last + 1, **fields}).insert().name
	label = (fields.pop("label", None) or name).strip()
	doc = frappe.get_doc("Wikify Filter", name)
	doc.update(fields)
	doc.save()
	if label != doc.name:
		return frappe.rename_doc("Wikify Filter", doc.name, label)
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_filter(name: str) -> None:
	frappe.only_for(ADMIN)
	frappe.delete_doc("Wikify Filter", name)


@frappe.whitelist()
def unsorted_count() -> int:
	frappe.only_for(ADMIN)
	return len(categorize.unsorted_imports())


@frappe.whitelist(methods=["POST"])
def sort_existing() -> int:
	"""Queue the categorize step for each import that Wikify has not sorted yet."""
	frappe.only_for(ADMIN)
	count = len(categorize.unsorted_imports())
	if count:
		categorize.enqueue_sort_existing()
	return count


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

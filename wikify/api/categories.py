from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from wikify import categories

FILTER_FIELDS = [
	"name",
	"label",
	"plural_label",
	"icon",
	"description",
	"allow_multiple",
	"show_in_list",
	"show_in_numbers",
	"empty_label",
	"empty_means_all",
	"set_on_project",
	"sort_order",
]


ADMIN = "System Manager"
LINK = "Wikify Category Link"
EDITABLE_FILTER_FIELDS = [field for field in FILTER_FIELDS if field not in ("name", "sort_order")]


@frappe.whitelist(methods=["GET"])
def get_filters(with_counts: bool = False) -> list[dict]:
	"""Every filter by `sort_order`, each with its values. Labels are not private, so any
	signed-in user may read them. `with_counts` adds admin-only document counts."""
	if with_counts:
		frappe.only_for(ADMIN)
	filters = frappe.get_all("Wikify Filter", fields=FILTER_FIELDS, order_by="sort_order asc, label asc")
	values = frappe.get_all(
		"Wikify Category",
		fields=["name", "label", "filter"],
		order_by="label asc",
	)
	if with_counts:
		counts = document_counts()
		for value in values:
			value["documents"] = counts.get(value.name, 0)
	for row in filters:
		row["values"] = [value for value in values if value.filter == row.name]
	return filters


def document_counts() -> dict[str, int]:
	"""How many documents hold each value."""
	return dict(
		frappe.get_all(
			LINK,
			filters={"parenttype": categories.IMPORT},
			fields=["category", {"COUNT": "*"}],
			group_by="category",
			as_list=True,
		)
	)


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
	"""Take the value off every document and project, then delete it. They stay."""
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


@frappe.whitelist(methods=["GET"])
def get_values(doctype: str, name: str) -> dict:
	holder = get_holder(doctype, name, "read")
	return {
		"can_write": holder.has_permission("write"),
		"values": categories.get_values([name], doctype).get(name, {}),
	}


@frappe.whitelist(methods=["POST"])
def set_values(doctype: str, name: str, filter: str, values: list[str]) -> list[str]:
	get_holder(doctype, name, "write")
	return categories.set_values(name, filter, values, doctype)


def get_holder(doctype: str, name: str, ptype: str) -> Document:
	if doctype not in (categories.IMPORT, categories.PROJECT):
		frappe.throw(_("Only documents and projects hold filter values."))
	holder = frappe.get_doc(doctype, name)
	holder.check_permission(ptype)
	return holder

"""Category filters, their values, and the values set on documents (imports).
See specs/1.0/02-categories.md."""

from __future__ import annotations

import frappe
from frappe import _

IMPORT = "Wikify Import"

SEEDED_FILTERS = [
	{
		"label": "Department",
		"icon": "lucide-building-2",
		"description": "The department that owns the document.",
		"allow_multiple": 0,
		"show_in_list": 1,
		"show_in_numbers": 1,
	},
	{
		"label": "Campus",
		"plural_label": "Campuses",
		"icon": "lucide-map-pin",
		"description": "The campuses where the document applies. Leave it empty when it applies to every campus.",
		"allow_multiple": 1,
		"show_in_list": 1,
		"show_in_numbers": 1,
		"empty_label": "All campuses",
		"empty_means_all": 1,
	},
	{
		"label": "Category",
		"icon": "lucide-tag",
		"plural_label": "Categories",
		"description": "What the document is about, such as Hostel, Admissions or Exams.",
		"allow_multiple": 1,
		"show_in_list": 1,
		"show_in_numbers": 0,
	},
	{
		"label": "Document type",
		"icon": "lucide-file-text",
		"description": "What kind of document it is, such as Policy, Handbook or Form.",
		"allow_multiple": 0,
		"show_in_list": 0,
		"show_in_numbers": 0,
	},
]


def seed_filters() -> None:
	if frappe.db.count("Wikify Filter"):
		return
	for sort_order, values in enumerate(SEEDED_FILTERS, start=1):
		frappe.get_doc({"doctype": "Wikify Filter", "sort_order": sort_order, **values}).insert(
			ignore_permissions=True
		)


def import_values(imports: list[str]) -> dict[str, dict[str, list[str]]]:
	"""{import: {filter: [category]}} in one query."""
	values = {}
	for row in frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": IMPORT, "parent": ["in", imports or [""]]},
		fields=["parent", "filter", "category"],
		order_by="idx asc",
	):
		values.setdefault(row.parent, {}).setdefault(row.filter, []).append(row.category)
	return values


def find_value(filter_name: str, label: str, exclude: str | None = None) -> str | None:
	"""The name of the filter's value whose label matches, ignoring case and spaces."""
	wanted = normalize(label)
	for row in frappe.get_all("Wikify Category", filters={"filter": filter_name}, fields=["name", "label"]):
		if row.name != exclude and normalize(row.label) == wanted:
			return row.name
	return None


def normalize(label: str) -> str:
	return "".join(label.split()).casefold()


def values_of(import_name: str, filter_name: str) -> list[str]:
	return frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": IMPORT, "parent": import_name, "filter": filter_name},
		order_by="idx asc",
		pluck="category",
	)


def set_values(import_name: str, filter_name: str, values: list[str]) -> list[str]:
	"""Set one filter's values on an import. Rows are written directly, so a running
	parse job's `db_set` on the import never races a full `save()` of it."""
	values = list(dict.fromkeys(values))
	check_values(filter_name, values)
	link = {"parenttype": IMPORT, "parent": import_name}
	frappe.db.delete("Wikify Category Link", {**link, "filter": filter_name})
	start = frappe.db.count("Wikify Category Link", link)
	for offset, value in enumerate(values, start=1):
		frappe.get_doc(
			{
				"doctype": "Wikify Category Link",
				**link,
				"parentfield": "categories",
				"idx": start + offset,
				"filter": filter_name,
				"category": value,
			}
		).db_insert()
	return values


def check_values(filter_name: str, values: list[str]) -> None:
	allow_multiple = frappe.db.get_value("Wikify Filter", filter_name, "allow_multiple")
	if allow_multiple is None:
		frappe.throw(_("Filter {0} not found.").format(filter_name), frappe.DoesNotExistError)
	if len(values) > 1 and not allow_multiple:
		frappe.throw(_("{0} takes one value.").format(frappe.bold(filter_name)))
	known = set(frappe.get_all("Wikify Category", filters={"filter": filter_name}, pluck="name"))
	if unknown := [value for value in values if value not in known]:
		frappe.throw(_("{0} is not a value of {1}.").format(", ".join(unknown), frappe.bold(filter_name)))

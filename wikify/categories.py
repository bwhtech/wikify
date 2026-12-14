"""Category filters and their values: seeding, inheritance, and the writes shared by the
API and the categorize step. See specs/1.0/02-categories.md."""

from __future__ import annotations

import frappe
from frappe import _

OWNER_DOCTYPES = ("Wikify Project", "Wikify Import")
LINK_FIELDS = ["parent", "parenttype", "category", "filter", "added_by", "page_no", "evidence"]

SEEDED_FILTERS = [
	{
		"label": "Department",
		"icon": "lucide-building-2",
		"description": "The department that owns the document.",
		"allow_multiple": 0,
		"ai_can_add": 0,
		"show_in_list": 1,
		"show_in_numbers": 1,
	},
	{
		"label": "Campus",
		"plural_label": "Campuses",
		"icon": "lucide-map-pin",
		"description": "The campuses where the document applies. Leave it empty when it applies to every campus.",
		"allow_multiple": 1,
		"ai_can_add": 0,
		"show_in_list": 1,
		"show_in_numbers": 1,
		"empty_label": "All campuses",
	},
	{
		"label": "Category",
		"icon": "lucide-tag",
		"plural_label": "Categories",
		"description": "What the document is about, such as Hostel, Admissions or Exams.",
		"allow_multiple": 1,
		"ai_can_add": 1,
		"show_in_list": 1,
		"show_in_numbers": 0,
	},
	{
		"label": "Document type",
		"icon": "lucide-file-text",
		"description": "What kind of document it is, such as Policy, Handbook or Form.",
		"allow_multiple": 0,
		"ai_can_add": 1,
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


def effective_values(imports: list[str]) -> dict[str, dict[str, list[dict]]]:
	"""{import: {filter: [link row]}} after inheritance: an import's own rows for a filter
	replace its project's rows for that filter. Inherited rows carry `inherited = True`."""
	if not imports:
		return {}
	project_of = dict(
		frappe.get_all(
			"Wikify Import", filters={"name": ["in", imports]}, fields=["name", "project"], as_list=1
		)
	)
	rows = frappe.get_all(
		"Wikify Category Link",
		filters={
			"parenttype": ["in", OWNER_DOCTYPES],
			"parent": ["in", [*project_of, *{p for p in project_of.values() if p}]],
		},
		fields=LINK_FIELDS,
		order_by="idx asc",
	)
	own, inherited = group_rows(rows)
	result = {}
	for name, project in project_of.items():
		values = {
			key: [{**link, "inherited": True} for link in links]
			for key, links in inherited.get(project, {}).items()
		}
		values.update(own.get(name, {}))
		result[name] = values
	return result


def find_value(filter_name: str, label: str, exclude: str | None = None) -> str | None:
	"""The name of the filter's value whose label matches, ignoring case and spaces."""
	wanted = normalize(label)
	for row in frappe.get_all("Wikify Category", filters={"filter": filter_name}, fields=["name", "label"]):
		if row.name != exclude and normalize(row.label) == wanted:
			return row.name
	return None


def normalize(label: str) -> str:
	return "".join(label.split()).casefold()


def values_of(doctype: str, name: str, filter_name: str) -> list[str]:
	return frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": doctype, "parent": name, "filter": filter_name},
		order_by="idx asc",
		pluck="category",
	)


def set_values(doctype: str, name: str, filter_name: str, values: list[str]) -> list[str]:
	"""Set one filter's values on a project or an import, as a user. An import whose
	values equal its project's drops its own rows, so later project changes flow through."""
	values = list(dict.fromkeys(values))
	check_values(filter_name, values)
	if doctype == "Wikify Import":
		project = frappe.db.get_value("Wikify Import", name, "project")
		if project and set(values) == set(values_of("Wikify Project", project, filter_name)):
			values = []
	replace_rows(doctype, name, filter_name, [{"category": value, "added_by": "User"} for value in values])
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


def replace_rows(doctype: str, name: str, filter_name: str, rows: list[dict]) -> None:
	"""Child rows are written directly so the parse job's `db_set` on the import never
	races a full `save()` of it."""
	frappe.db.delete("Wikify Category Link", {"parenttype": doctype, "parent": name, "filter": filter_name})
	start = frappe.db.count("Wikify Category Link", {"parenttype": doctype, "parent": name})
	for offset, row in enumerate(rows, start=1):
		frappe.get_doc(
			{
				"doctype": "Wikify Category Link",
				"parenttype": doctype,
				"parent": name,
				"parentfield": "categories",
				"idx": start + offset,
				"filter": filter_name,
				**row,
			}
		).db_insert()


def group_rows(rows: list[dict]) -> tuple[dict, dict]:
	own, inherited = {}, {}
	for row in rows:
		target = own if row.parenttype == "Wikify Import" else inherited
		link = {key: row[key] for key in LINK_FIELDS[2:]}
		target.setdefault(row.parent, {}).setdefault(row.filter, []).append(link)
	return own, inherited

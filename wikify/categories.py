"""Category filters, their values, the values set on documents (imports), and the
defaults a project gives its new documents. See specs/1.0/02-categories.md."""

from __future__ import annotations

import frappe
from frappe import _

IMPORT = "Wikify Import"
PROJECT = "Wikify Project"
SECTION = "Source Section"
DOCUMENT_LEVEL = "Document"
PAGE_LEVEL = "Page"
TAGS_FILTER = "Tags"

TAGS_SEED = {
	"label": TAGS_FILTER,
	"plural_label": "Tags",
	"icon": "lucide-tags",
	"description": "Topics for each wiki page. Wikify assigns them while reading a PDF, and you can edit them on each page.",
	"level": PAGE_LEVEL,
	"allow_multiple": 1,
	"show_in_list": 1,
	"show_in_numbers": 0,
	"empty_label": "Untagged",
	"empty_means_all": 0,
	"set_on_project": 0,
}

SEEDED_FILTERS = [
	{
		"label": "Department",
		"icon": "lucide-building-2",
		"description": "The department that owns the document.",
		"allow_multiple": 0,
		"show_in_list": 1,
		"show_in_numbers": 1,
		"set_on_project": 1,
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
		"set_on_project": 1,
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
		"values": [
			"Policy",
			"Rules",
			"Handbook",
			"Procedure",
			"Circular",
			"Form",
			"Report",
			"Brochure",
		],
	},
	TAGS_SEED,
]


def seed_filters() -> None:
	if frappe.db.count("Wikify Filter"):
		return
	for sort_order, seed in enumerate(SEEDED_FILTERS, start=1):
		fields = {key: value for key, value in seed.items() if key != "values"}
		frappe.get_doc({"doctype": "Wikify Filter", "sort_order": sort_order, **fields}).insert(
			ignore_permissions=True
		)
	seed_values()


def seed_tags_filter() -> None:
	"""Add a seeded page-level Tags filter on existing sites that do not already have one."""
	if frappe.db.exists("Wikify Filter", {"level": PAGE_LEVEL}):
		return
	label = TAGS_FILTER if not frappe.db.exists("Wikify Filter", TAGS_FILTER) else "Page tags"
	plural = label if label.endswith("s") else f"{label}s"
	last = max(frappe.get_all("Wikify Filter", pluck="sort_order"), default=0) or 0
	frappe.get_doc(
		{
			"doctype": "Wikify Filter",
			"sort_order": last + 1,
			**TAGS_SEED,
			"label": label,
			"plural_label": plural,
		}
	).insert(ignore_permissions=True)


def page_tag_filter() -> str | None:
	"""The page-level filter used by automatic section tagging."""
	if frappe.db.exists("Wikify Filter", {"name": TAGS_FILTER, "level": PAGE_LEVEL}):
		return TAGS_FILTER
	rows = frappe.get_all(
		"Wikify Filter",
		filters={"level": PAGE_LEVEL},
		pluck="name",
		order_by="sort_order asc, label asc",
		limit=1,
	)
	return rows[0] if rows else None


def ensure_value(filter_name: str, label: str) -> tuple[str, bool]:
	"""Return `(category_name, created)` for `label` under `filter_name`, matching case-
	and space-insensitively before creating a new Wikify Category. Serializes inserts per
	filter with a row lock so parallel batch imports never create duplicate tags."""
	clean = " ".join((label or "").split())
	if existing := find_value(filter_name, clean):
		return existing, False
	frappe.db.sql("select name from `tabWikify Filter` where name = %s for update", (filter_name,))
	if existing := find_value(filter_name, clean):
		return existing, False
	try:
		doc = frappe.get_doc({"doctype": "Wikify Category", "filter": filter_name, "label": clean}).insert(
			ignore_permissions=True
		)
		return doc.name, True
	except frappe.DuplicateEntryError:
		existing = find_value(filter_name, clean)
		if existing:
			return existing, False
		raise


def seed_values() -> None:
	"""Give each seeded filter its values, unless it already has any."""
	for seed in SEEDED_FILTERS:
		filter_name = seed["label"]
		if not frappe.db.exists("Wikify Filter", filter_name):
			continue
		if frappe.db.exists("Wikify Category", {"filter": filter_name}):
			continue
		for label in seed.get("values", []):
			frappe.get_doc({"doctype": "Wikify Category", "filter": filter_name, "label": label}).insert(
				ignore_permissions=True
			)


def get_values(names: list[str], doctype: str = IMPORT) -> dict[str, dict[str, list[str]]]:
	"""{name: {filter: [category]}} in one query."""
	values = {}
	for row in frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": doctype, "parent": ["in", names or [""]]},
		fields=["parent", "filter", "category"],
		order_by="idx asc",
	):
		values.setdefault(row.parent, {}).setdefault(row.filter, []).append(row.category)
	return values


def project_defaults(project: str) -> list[dict]:
	filters = frappe.get_all("Wikify Filter", filters={"set_on_project": 1}, pluck="name")
	return frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": PROJECT, "parent": project, "filter": ["in", filters or [""]]},
		fields=["filter", "category"],
		order_by="idx asc",
	)


def find_value(filter_name: str, label: str, exclude: str | None = None) -> str | None:
	"""The name of the filter's value whose label matches, ignoring case and spaces."""
	wanted = normalize(label)
	for row in frappe.get_all("Wikify Category", filters={"filter": filter_name}, fields=["name", "label"]):
		if row.name != exclude and normalize(row.label) == wanted:
			return row.name
	return None


def normalize(label: str) -> str:
	return "".join(label.split()).casefold()


def values_of(name: str, filter_name: str, doctype: str = IMPORT) -> list[str]:
	return frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": doctype, "parent": name, "filter": filter_name},
		order_by="idx asc",
		pluck="category",
	)


def set_values(name: str, filter_name: str, values: list[str], doctype: str = IMPORT) -> list[str]:
	"""Set one filter's values on an import or a project. Rows are written directly, so a running
	parse job's `db_set` on the import never races a full `save()` of it."""
	values = list(dict.fromkeys(values))
	check_values(filter_name, values, doctype)
	link = {"parenttype": doctype, "parent": name}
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


def check_values(filter_name: str, values: list[str], doctype: str) -> None:
	options = frappe.db.get_value(
		"Wikify Filter", filter_name, ["allow_multiple", "set_on_project", "level"], as_dict=True
	)
	if not options:
		frappe.throw(_("Filter {0} not found.").format(filter_name), frappe.DoesNotExistError)
	is_page = (options.level or DOCUMENT_LEVEL) == PAGE_LEVEL
	if doctype == SECTION and not is_page:
		frappe.throw(_("{0} is set on each document, not on a page.").format(frappe.bold(filter_name)))
	if doctype in (IMPORT, PROJECT) and is_page:
		frappe.throw(_("{0} is set on each wiki page, not on a document.").format(frappe.bold(filter_name)))
	if doctype == PROJECT and not options.set_on_project:
		frappe.throw(_("{0} is set on each document, not on a project.").format(frappe.bold(filter_name)))
	if len(values) > 1 and not options.allow_multiple:
		frappe.throw(_("{0} takes one value.").format(frappe.bold(filter_name)))
	known = set(frappe.get_all("Wikify Category", filters={"filter": filter_name}, pluck="name"))
	if unknown := [value for value in values if value not in known]:
		frappe.throw(_("{0} is not a value of {1}.").format(", ".join(unknown), frappe.bold(filter_name)))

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


def rename_value(category: str, label: str) -> dict:
	"""Rename one Wikify Category value and return old/new labels."""
	doc = frappe.get_doc("Wikify Category", category)
	old_label = doc.label
	doc.label = label
	doc.save()
	return {"name": doc.name, "filter": doc.filter, "old_label": old_label, "label": doc.label}


def merge_values(sources: list[str], into: str) -> dict:
	"""Point every link from each category in `sources` at `into`, drop duplicates, and delete `sources`."""
	target = frappe.get_doc("Wikify Category", into)
	unique_sources = list(dict.fromkeys(sources))
	if not unique_sources:
		frappe.throw(_("Choose at least one value to merge."))
	source_docs = [frappe.get_doc("Wikify Category", name) for name in unique_sources]
	for source in source_docs:
		if source.name == target.name or source.filter != target.filter:
			frappe.throw(_("Merge into another value of {0}.").format(frappe.bold(source.filter)))

	moved_links = 0
	merged_labels: list[str] = []
	for source in source_docs:
		have_target = frappe.get_all(
			"Wikify Category Link", filters={"category": target.name}, fields=["parenttype", "parent"]
		)
		by_type: dict[str, list[str]] = {}
		for row in have_target:
			by_type.setdefault(row.parenttype, []).append(row.parent)
		for parenttype, parents in by_type.items():
			frappe.db.delete(
				"Wikify Category Link",
				{"category": source.name, "parenttype": parenttype, "parent": ["in", parents]},
			)
		remaining = frappe.db.count("Wikify Category Link", {"category": source.name})
		if remaining:
			frappe.db.set_value("Wikify Category Link", {"category": source.name}, "category", target.name)
			moved_links += remaining
		merged_labels.append(source.label)
		source.delete()

	return {
		"target": target.name,
		"target_label": target.label,
		"filter": target.filter,
		"merged_labels": merged_labels,
		"moved_links": moved_links,
	}


def remove_value(category: str) -> dict:
	"""Take the value off every document, page and project, then delete it."""
	doc = frappe.get_doc("Wikify Category", category)
	removed_links = frappe.db.count("Wikify Category Link", {"category": doc.name})
	frappe.db.delete("Wikify Category Link", {"category": doc.name})
	info = {"name": doc.name, "label": doc.label, "filter": doc.filter, "removed_links": removed_links}
	doc.delete()
	return info


def bulk_edit_section_tags(
	sections: list[str],
	filter_name: str,
	*,
	add: list[str] | None = None,
	remove: list[str] | None = None,
	replace: list[str] | None = None,
) -> dict[str, list[str]]:
	"""Apply add/remove or replace edits for one page-level filter across many Source Sections."""
	unique_sections = list(dict.fromkeys(sections))
	if not unique_sections:
		return {}
	options = _require_page_filter(filter_name)
	add_list = list(dict.fromkeys(add or []))
	remove_set = set(remove or [])
	replace_list = list(dict.fromkeys(replace)) if replace is not None else None
	if replace_list is not None:
		check_values(filter_name, replace_list, SECTION)
	elif add_list:
		check_values(filter_name, add_list, SECTION)

	existing = get_values(unique_sections, SECTION)
	updated: dict[str, list[str]] = {}
	for section_name in unique_sections:
		current = list(existing.get(section_name, {}).get(filter_name, []))
		next_vals = _compute_next_section_values(
			current,
			allow_multiple=bool(options.allow_multiple),
			add_list=add_list,
			remove_set=remove_set,
			replace_list=replace_list,
		)
		if next_vals != current:
			set_values(section_name, filter_name, next_vals, SECTION)
			updated[section_name] = next_vals
	return updated


def _require_page_filter(filter_name: str) -> frappe._dict:
	options = frappe.db.get_value("Wikify Filter", filter_name, ["allow_multiple", "level"], as_dict=True)
	if not options:
		frappe.throw(_("Filter {0} not found.").format(filter_name), frappe.DoesNotExistError)
	if (options.level or DOCUMENT_LEVEL) != PAGE_LEVEL:
		frappe.throw(_("{0} is set on each document, not on a page.").format(frappe.bold(filter_name)))
	return options


def _compute_next_section_values(
	current: list[str],
	*,
	allow_multiple: bool,
	add_list: list[str],
	remove_set: set[str],
	replace_list: list[str] | None,
) -> list[str]:
	if replace_list is not None:
		return list(replace_list)
	next_vals = [val for val in current if val not in remove_set]
	if not add_list:
		return next_vals
	if not allow_multiple:
		return [add_list[0]]
	for val in add_list:
		if val not in next_vals:
			next_vals.append(val)
	return next_vals


def sections_for_wiki_documents(wiki_documents: list[str]) -> dict[str, str]:
	"""Map each editable content Wiki Document name to its Source Section name.
	Pure group containers (is_group=1) are excluded."""
	names = list(dict.fromkeys(wiki_documents))
	if not names:
		return {}
	docs = frappe.get_all(
		"Wiki Document",
		filters={"name": ["in", names], "is_group": 0},
		fields=["name", "parent_wiki_document", "route"],
	)
	if not docs:
		return {}
	leaf_names = [doc.name for doc in docs]
	parent_names = list({doc.parent_wiki_document for doc in docs if doc.parent_wiki_document})
	leaf_sections = dict(
		frappe.get_all(
			SECTION,
			filters={"wiki_document": ["in", leaf_names]},
			fields=["wiki_document", "name"],
			as_list=True,
		)
	)
	group_sections = (
		dict(
			frappe.get_all(
				SECTION,
				filters={"wiki_document": ["in", parent_names]},
				fields=["wiki_document", "name"],
				as_list=True,
			)
		)
		if parent_names
		else {}
	)
	mapping: dict[str, str] = {}
	for doc in docs:
		if section_name := leaf_sections.get(doc.name):
			mapping[doc.name] = section_name
		elif (
			doc.parent_wiki_document
			and (group_section := group_sections.get(doc.parent_wiki_document))
			and (doc.route or "").endswith(f"-{group_section}")
		):
			mapping[doc.name] = group_section
	return mapping

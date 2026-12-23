from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from wikify import categories
from wikify.roles import only_for_managers

FILTER_FIELDS = [
	"name",
	"label",
	"plural_label",
	"icon",
	"description",
	"level",
	"allow_multiple",
	"show_in_list",
	"show_in_numbers",
	"empty_label",
	"empty_means_all",
	"set_on_project",
	"sort_order",
]


LINK = "Wikify Category Link"
EDITABLE_FILTER_FIELDS = [field for field in FILTER_FIELDS if field not in ("name", "sort_order", "level")]
CREATABLE_FILTER_FIELDS = [*EDITABLE_FILTER_FIELDS, "level"]


@frappe.whitelist(methods=["GET"])
def get_filters(with_counts: bool = False) -> list[dict]:
	"""Every filter by `sort_order`, each with its values. Labels are not private, so any
	signed-in user may read them. `with_counts` adds document counts, for managers only."""
	if with_counts:
		only_for_managers()
	filters = frappe.get_all("Wikify Filter", fields=FILTER_FIELDS, order_by="sort_order asc, label asc")
	values = frappe.get_all(
		"Wikify Category",
		fields=["name", "label", "filter"],
		order_by="label asc",
	)
	if with_counts:
		doc_counts = document_counts()
		sec_counts = section_counts()
		level_by_filter = {row.name: row.level or categories.DOCUMENT_LEVEL for row in filters}
		for value in values:
			counts = sec_counts if level_by_filter.get(value.filter) == categories.PAGE_LEVEL else doc_counts
			value["documents"] = counts.get(value.name, 0)
	for row in filters:
		row["level"] = row.level or categories.DOCUMENT_LEVEL
		row["values"] = [value for value in values if value.filter == row.name]
	return filters


def document_counts(doctype: str = categories.IMPORT) -> dict[str, int]:
	"""How many documents, or projects, hold each value."""
	return dict(
		frappe.get_all(
			LINK,
			filters={"parenttype": doctype},
			fields=["category", {"COUNT": "*"}],
			group_by="category",
			as_list=True,
		)
	)


def section_counts() -> dict[str, int]:
	"""How many live wiki pages (included Source Sections with an existing Wiki Document)
	hold each page-level value."""
	rows = frappe.db.sql(
		"""select l.category, count(*)
		from `tabWikify Category Link` l
		join `tabSource Section` s on s.name = l.parent
		join `tabWiki Document` w on w.name = s.wiki_document
		where l.parenttype = %s and s.include_in_wiki = 1
		group by l.category""",
		(categories.SECTION,),
	)
	return dict(rows)


@frappe.whitelist(methods=["POST"])
def rename(category: str, label: str) -> dict:
	only_for_managers()
	return categories.rename_value(category, label)


@frappe.whitelist(methods=["POST"])
def merge(category: str, into: str) -> dict:
	"""Point every link to `category` at `into`, drop the duplicates, then delete `category`."""
	only_for_managers()
	return categories.merge_values([category], into)


@frappe.whitelist(methods=["POST"])
def merge_many(sources: list[str] | str, into: str) -> dict:
	"""Merge multiple values of the same filter into `into`, then delete them."""
	only_for_managers()
	source_list = _as_list(sources)
	return categories.merge_values(source_list, into)


@frappe.whitelist(methods=["POST"])
def remove(category: str) -> dict:
	"""Take the value off every document, page and project, then delete it. They stay."""
	only_for_managers()
	return categories.remove_value(category)


@frappe.whitelist(methods=["POST"])
def bulk_edit_page_tags(
	filter: str,
	sections: list[str] | str | None = None,
	wiki_documents: list[str] | str | None = None,
	add: list[str] | str | None = None,
	remove: list[str] | str | None = None,
	replace: list[str] | str | None = None,
) -> dict:
	"""Add, remove, or replace page-level tags across multiple Source Sections or Wiki Documents."""
	section_list = _as_list(sections)
	wiki_list = _as_list(wiki_documents)
	skipped = 0
	if wiki_list:
		mapped = categories.sections_for_wiki_documents(wiki_list)
		for doc_name in dict.fromkeys(wiki_list):
			if sec := mapped.get(doc_name):
				section_list.append(sec)
			else:
				skipped += 1
	unique_sections = list(dict.fromkeys(section_list))
	if not unique_sections:
		return {"updated": 0, "total": 0, "skipped": skipped, "sections": {}}

	# Authorize every target before writing any row.
	for sec in unique_sections:
		get_holder(categories.SECTION, sec, "write")

	replace_list = None if replace is None else _as_list(replace)
	add_list = _as_list(add)
	remove_list = _as_list(remove)
	updated = categories.bulk_edit_values(
		unique_sections,
		filter,
		categories.SECTION,
		add=add_list,
		remove=remove_list,
		replace=replace_list,
	)
	return {
		"updated": len(updated),
		"total": len(unique_sections),
		"skipped": skipped,
		"sections": updated,
	}


def _as_list(value: list[str] | str | None) -> list[str]:
	if value is None:
		return []
	if isinstance(value, str):
		parsed = frappe.parse_json(value)
		return list(parsed) if isinstance(parsed, list) else ([parsed] if parsed else [])
	return list(value)


@frappe.whitelist(methods=["POST"])
def save_filter(name: str | None = None, values: dict | None = None) -> str:
	"""Create a filter when `name` is empty, otherwise update it. A new label renames it."""
	only_for_managers()
	if not name:
		fields = {key: value for key, value in (values or {}).items() if key in CREATABLE_FILTER_FIELDS}
		last = max(frappe.get_all("Wikify Filter", pluck="sort_order"), default=0) or 0
		return frappe.get_doc({"doctype": "Wikify Filter", "sort_order": last + 1, **fields}).insert().name
	fields = {key: value for key, value in (values or {}).items() if key in EDITABLE_FILTER_FIELDS}
	label = (fields.pop("label", None) or name).strip()
	doc = frappe.get_doc("Wikify Filter", name)
	doc.update(fields)
	doc.save()
	if label != doc.name:
		return frappe.rename_doc("Wikify Filter", doc.name, label)
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_filter(name: str) -> None:
	only_for_managers()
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
	if doctype == categories.SECTION:
		source_document = frappe.db.get_value(categories.SECTION, name, "source_document")
		if not source_document:
			frappe.throw(_("Section {0} not found.").format(name), frappe.DoesNotExistError)
		import_name = frappe.db.get_value(categories.IMPORT, {"source_document": source_document}, "name")
		holder = (
			frappe.get_doc(categories.IMPORT, import_name)
			if import_name
			else frappe.get_doc(categories.SECTION, name)
		)
		holder.check_permission(ptype)
		return holder
	if doctype not in (categories.IMPORT, categories.PROJECT):
		frappe.throw(_("Only documents, pages and projects hold filter values."))
	holder = frappe.get_doc(doctype, name)
	holder.check_permission(ptype)
	return holder

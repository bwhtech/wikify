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
	"level",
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
EDITABLE_FILTER_FIELDS = [field for field in FILTER_FIELDS if field not in ("name", "sort_order", "level")]
CREATABLE_FILTER_FIELDS = [*EDITABLE_FILTER_FIELDS, "level"]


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
	have_target = frappe.get_all(LINK, filters={"category": target.name}, fields=["parenttype", "parent"])
	by_type: dict[str, list[str]] = {}
	for row in have_target:
		by_type.setdefault(row.parenttype, []).append(row.parent)
	for parenttype, parents in by_type.items():
		frappe.db.delete(LINK, {"category": source.name, "parenttype": parenttype, "parent": ["in", parents]})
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

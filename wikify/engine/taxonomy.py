"""The Section Type taxonomy: add, relabel and merge types."""

from __future__ import annotations

import frappe
from frappe import _

from wikify.rag import events


def create_section_type(
	type_name: str, label: str | None = None, description: str | None = None, color: str | None = None
) -> dict:
	from wikify.wikify.doctype.section_type.section_type import find_by_normalized_label

	key = frappe.scrub((type_name or "").strip()).strip("_")
	if not key:
		frappe.throw(_("Provide a type name."))
	if frappe.db.exists("Section Type", key):
		return {"ok": True, "type_name": key, "existed": True}
	canonical = find_by_normalized_label(label or type_name)
	if canonical:
		return {"ok": True, "type_name": canonical, "existed": True}
	doc = frappe.new_doc("Section Type")
	doc.type_name = key
	doc.label = (label or type_name).strip()
	doc.description = (description or "").strip() or None
	doc.color = (color or "").strip() or None
	doc.insert(ignore_permissions=True)
	return {"ok": True, "type_name": key, "existed": False}


def rename_section_type(type_name: str, label: str) -> dict:
	label = (label or "").strip()
	if not label:
		frappe.throw(_("Label can't be empty."))
	doc = frappe.get_doc("Section Type", type_name)
	old_label = doc.label or doc.name
	doc.label = label
	doc.save()
	return {"type_name": doc.name, "old_label": old_label, "label": doc.label}


def merge_section_types(source: str, target: str) -> dict:
	if source == target:
		frappe.throw(_("Pick two different Section Types to merge."))
	for type_name in (source, target):
		if not frappe.db.exists("Section Type", type_name):
			frappe.throw(_("Unknown Section Type {0}.").format(type_name))
	if frappe.db.get_value("Section Type", source, "is_other"):
		frappe.throw(_("{0} is the catch-all type the classifier falls back to.").format(source))
	frappe.has_permission("Section Type", ptype="delete", doc=source, throw=True)
	section_names = frappe.get_all("Source Section", filters={"section_type": source}, pluck="name")
	frappe.rename_doc("Section Type", source, target, merge=True)
	events.section_content_changed(section_names)
	return {"source": source, "target": target, "moved": len(section_names)}

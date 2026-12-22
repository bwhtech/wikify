"""App install hooks."""

from __future__ import annotations

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from wikify.categories import seed_filters
from wikify.roles import ensure_roles

WIKI_TITLE_DOCTYPES = ("Wiki Document", "Wiki Revision Item")
WIDE_TEXT_COLUMNS = ("text", "mediumtext", "longtext")


def before_install() -> None:
	ensure_roles()


def after_install() -> None:
	ensure_roles()
	add_wiki_title_customizations()
	seed_filters()


def after_app_install(app_name: str) -> None:
	if app_name == "wiki":
		add_wiki_title_customizations()


def add_wiki_title_customizations() -> None:
	if "wiki" not in frappe.get_installed_apps():
		return
	for doctype in WIKI_TITLE_DOCTYPES:
		# Checked against the Property Setter row itself, not frappe.get_meta() — the
		# meta cache is process-level and survives a rolled-back test transaction,
		# which would otherwise make this wrongly skip re-creating the row.
		has_setter = frappe.db.exists(
			"Property Setter", {"doc_type": doctype, "field_name": "title", "property": "fieldtype"}
		)
		if not has_setter:
			make_property_setter(
				doctype, "title", "fieldtype", "Small Text", "Select", validate_fields_for_doctype=False
			)
		# A property setter only changes the meta; updatedb is what widens the MariaDB column.
		if frappe.db.get_column_type(doctype, "title") not in WIDE_TEXT_COLUMNS:
			frappe.db.updatedb(doctype)

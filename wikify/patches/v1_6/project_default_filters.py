import frappe


def execute():
	seeded = {"name": ["in", ["Department", "Campus"]]}
	frappe.db.set_value("Wikify Filter", seeded, "set_on_project", 1, update_modified=False)

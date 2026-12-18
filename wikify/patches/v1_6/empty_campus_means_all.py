import frappe


def execute():
	seeded = {"name": "Campus", "empty_label": "All campuses"}
	frappe.db.set_value("Wikify Filter", seeded, "empty_means_all", 1, update_modified=False)

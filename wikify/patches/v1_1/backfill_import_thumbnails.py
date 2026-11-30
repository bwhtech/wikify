import frappe


def execute():
	for name in frappe.get_all("Wikify Import", filters={"thumbnail": ("is", "not set")}, pluck="name"):
		frappe.get_doc("Wikify Import", name).make_thumbnail()

import frappe

from wikify.source_pdf import attach_to_import, find_import_file


def execute():
	for name in frappe.get_all("Wikify Import", filters={"pdf": ["is", "set"]}, pluck="name"):
		if not find_import_file(name):
			attach_to_import(name)

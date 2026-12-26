import frappe

from wikify.source_pdf import attach_to_import, find_import_file


def execute():
	for name in frappe.get_all("Wikify Import", filters={"pdf": ["is", "set"]}, pluck="name"):
		if find_import_file(name):
			continue
		try:
			attach_to_import(name)
		except (OSError, frappe.ValidationError):
			# A PDF that is gone from the disk must not stop the migration of the site.
			frappe.log_error(f"Could not attach the PDF of {name}")

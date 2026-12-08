import frappe


def execute():
	# Message first: it links to Session.
	for doctype in ("Wikify Agent Message", "Wikify Agent Session"):
		frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
		# deleting a DocType leaves its table behind
		frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `tab{doctype}`")

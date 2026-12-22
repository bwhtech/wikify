import frappe

# Message first: it links to Session.
DROPPED_DOCTYPES = ("Wikify Agent Message", "Wikify Agent Session")


def execute():
	for doctype in DROPPED_DOCTYPES:
		frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
		frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `tab{doctype}`")
	frappe.db.delete("Singles", {"doctype": "Wikify Settings", "field": "agent_model"})
	if frappe.db.has_column("Wikify Project", "agent_model"):
		frappe.db.sql_ddl("ALTER TABLE `tabWikify Project` DROP COLUMN `agent_model`")

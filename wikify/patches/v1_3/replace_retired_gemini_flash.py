import frappe

RETIRED = "google/gemini-2.5-flash"
REPLACEMENT = "google/gemini-3-flash-preview"


def execute():
	for field in ("cleanup_model", "classifier_model"):
		if frappe.db.get_single_value("Wikify Settings", field) == RETIRED:
			frappe.db.set_single_value("Wikify Settings", field, REPLACEMENT)

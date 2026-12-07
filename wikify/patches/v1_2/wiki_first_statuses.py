import frappe
from frappe.utils.background_jobs import is_job_enqueued

from wikify.jobs._util import IMPORT_JOB_TIMEOUT, import_job_id

RUNNING = ("Draft", "Queued", "Parsing", "Remediating", "Generating Wiki")
IN_REVIEW = ("Review", "Tree Review", "Graphed")


def execute():
	for row in frappe.get_all("Wikify Import", fields=["name", "status", "wiki_space", "source_document"]):
		status = new_status(row)
		needs_draft = status == "In Review" and not row.wiki_space and row.source_document
		if needs_draft:
			status = "Processing"
		if status != row.status:
			frappe.db.set_value("Wikify Import", row.name, "status", status, update_modified=False)
		if needs_draft:
			frappe.enqueue(
				"wikify.jobs.generate.run",
				queue="long",
				timeout=IMPORT_JOB_TIMEOUT,
				job_id=import_job_id(row.name),
				import_name=row.name,
				enqueue_after_commit=True,
			)


def new_status(row) -> str:
	if row.status in RUNNING:
		return "Processing" if is_job_enqueued(import_job_id(row.name)) else "Failed"
	if row.status in IN_REVIEW:
		return "In Review"
	if row.status == "Stopped":
		return "In Review" if row.wiki_space else "Failed"
	if row.status == "Completed":
		return "Published"
	return row.status

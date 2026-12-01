from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.background_jobs import is_job_enqueued

from wikify.engine.generate import publish_wiki
from wikify.jobs._util import IMPORT_JOB_TIMEOUT, import_job_id, log, publish_progress

MAX_BATCH = 25


def assert_readable_file(file_url: str) -> None:
	names = frappe.get_all("File", filters={"file_url": file_url}, pluck="name")
	if not any(frappe.has_permission("File", ptype="read", doc=name) for name in names):
		frappe.throw(_("You are not allowed to import {0}.").format(file_url), frappe.PermissionError)


def _create_import(pdf_file_url: str, title: str, project: str) -> str:
	imp = frappe.new_doc("Wikify Import")
	imp.import_title = title or pdf_file_url.rsplit("/", 1)[-1].removesuffix(".pdf")
	imp.pdf = pdf_file_url
	imp.project = project
	imp.status = "Processing"
	imp.stage_label = "Queued"
	imp.insert()

	frappe.enqueue(
		"wikify.jobs.parse.run",
		queue="long",
		timeout=IMPORT_JOB_TIMEOUT,
		job_id=import_job_id(imp.name),
		import_name=imp.name,
	)
	return imp.name


@frappe.whitelist(methods=["POST"])
def start_import(pdf_file_url: str, title: str, project: str) -> str:
	assert_readable_file(pdf_file_url)
	return _create_import(pdf_file_url, title, project)


@frappe.whitelist(methods=["POST"])
def start_imports(files: list[dict] | str, project: str) -> list[str]:
	if isinstance(files, str):
		files = frappe.parse_json(files)
	if not files:
		frappe.throw(_("No files to import."))
	if len(files) > MAX_BATCH:
		frappe.throw(f"Import at most {MAX_BATCH} PDFs at a time (got {len(files)}).")

	if any(not f.get("file_url") for f in files):
		frappe.throw(_("Every file needs a file_url."))

	for uploaded_file in files:
		assert_readable_file(uploaded_file["file_url"])

	return [_create_import(f["file_url"], f.get("title"), project) for f in files]


@frappe.whitelist(methods=["POST"])
def trigger_remediation(import_name: str, scope: str = "flagged") -> str:
	if scope not in ("flagged", "all", "failed"):
		frappe.throw(f"Invalid scope: {scope!r} (expected 'flagged', 'all' or 'failed').")

	imp = frappe.get_doc("Wikify Import", import_name)
	if not imp.source_document:
		frappe.throw(_("Nothing to remediate — parse hasn't produced a document yet."))
	if imp.status not in ("In Review", "Failed"):
		frappe.throw(f"Can only remediate from In Review or Failed (current status: {imp.status}).")
	if is_job_enqueued(import_job_id(import_name)):
		frappe.throw(_("This import is still being processed. Try again once it finishes."))

	imp.db_set({"status": "Processing", "stage_label": "Queued", "error": None})
	frappe.enqueue(
		"wikify.jobs.remediate.run",
		queue="long",
		timeout=IMPORT_JOB_TIMEOUT,
		job_id=import_job_id(import_name),
		import_name=import_name,
		scope=scope,
	)
	return import_name


@frappe.whitelist(methods=["POST"])
def reclassify(import_name: str) -> str:
	imp = frappe.get_doc("Wikify Import", import_name)
	if not imp.source_document:
		frappe.throw(_("Nothing to classify — parse hasn't produced a document yet."))

	frappe.enqueue(
		"wikify.jobs.classify.run",
		queue="long",
		timeout=1800,
		import_name=import_name,
	)
	return import_name


@frappe.whitelist(methods=["POST"])
def publish(import_name: str) -> str:
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("write")
	if imp.status != "In Review" or not imp.wiki_space:
		frappe.throw(_("Only a document in review with a draft wiki can be published."))

	pages = publish_wiki(imp.wiki_space)
	log(import_name, "info", "generate", f"Published the wiki ({pages} pages)")
	publish_progress(import_name, 100, "Published", status="Published")
	return import_name

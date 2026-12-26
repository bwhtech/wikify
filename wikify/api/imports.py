from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from wikify.api.permission import assert_readable_file, can_edit_wiki_space
from wikify.engine import pdf_utils, settings
from wikify.engine.generate import publish_wiki
from wikify.jobs import stalled
from wikify.jobs._util import (
	IMPORT_JOB_TIMEOUT,
	import_job_id,
	invalidate_import_run,
	log,
	publish_progress,
)

MAX_BATCH = 25


def assert_page_limit(file_url: str) -> None:
	limit = cint(settings.get("max_pdf_pages")) or settings.DEFAULTS["max_pdf_pages"]
	file = frappe.get_doc("File", {"file_url": file_url})
	try:
		pages = pdf_utils.page_count(file.get_full_path())
	except Exception:
		# A broken PDF still imports; the parse job reports it properly.
		return
	if pages > limit:
		frappe.throw(
			_("{0} has {1} pages. The limit is {2} pages per PDF. Split it into smaller PDFs.").format(
				file.file_name, pages, limit
			)
		)


def _create_import(pdf_file_url: str, title: str, project: str) -> str:
	imp = frappe.new_doc("Wikify Import")
	imp.import_title = title or pdf_file_url.rsplit("/", 1)[-1].removesuffix(".pdf")
	imp.pdf = pdf_file_url
	imp.project = project
	imp.status = "Processing"
	imp.stage_label = "Queued"
	imp.insert()
	_enqueue_parse(imp.name)
	return imp.name


def _enqueue_parse(import_name: str) -> None:
	frappe.enqueue(
		"wikify.jobs.parse.run",
		queue="long",
		timeout=IMPORT_JOB_TIMEOUT,
		job_id=import_job_id(import_name),
		import_name=import_name,
	)


@frappe.whitelist(methods=["POST"])
def start_import(pdf_file_url: str, title: str, project: str) -> str:
	frappe.has_permission("Wikify Import", "create", throw=True)
	assert_readable_file(pdf_file_url)
	assert_page_limit(pdf_file_url)
	return _create_import(pdf_file_url, title, project)


@frappe.whitelist(methods=["POST"])
def start_imports(files: list[dict] | str, project: str) -> list[str]:
	frappe.has_permission("Wikify Import", "create", throw=True)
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
		assert_page_limit(uploaded_file["file_url"])

	return [_create_import(f["file_url"], f.get("title"), project) for f in files]


@frappe.whitelist(methods=["POST"])
def retry(import_name: str) -> str:
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("write")
	if imp.status != "Failed":
		frappe.throw(_("Only a failed import can be retried."))
	job_id = import_job_id(import_name)
	stalled.clear_dead_job(job_id)
	if is_job_enqueued(job_id):
		frappe.throw(_("This import is already being processed."))
	imp.db_set(
		{
			"status": "Processing",
			"stage_label": "Queued",
			"stage_progress": 0,
			"error": None,
			# Cleared so the page can tell a queued retry from a running one.
			"started_at": None,
			"completed_at": None,
		}
	)
	invalidate_import_run(import_name)
	log(import_name, "info", "parse", "Retrying the import", event="import.retry")
	_enqueue_parse(import_name)
	return import_name


@frappe.whitelist(methods=["POST"])
def check_stalled(import_name: str) -> bool:
	"""Mark the import failed if its job is gone. The page calls this when it opens."""
	frappe.get_doc("Wikify Import", import_name).check_permission("write")
	return stalled.check_import(import_name)


@frappe.whitelist(methods=["POST"])
def publish(import_name: str) -> str:
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("write")
	if imp.status != "In Review" or not imp.wiki_space:
		frappe.throw(_("Only a document in review with a draft wiki can be published."))
	if not can_edit_wiki_space(imp.wiki_space):
		frappe.throw(_("You are not allowed to change this wiki."), frappe.PermissionError)

	started = now_datetime()
	pages = publish_wiki(imp.wiki_space)
	log(
		import_name,
		"info",
		"generate",
		f"Published the wiki ({pages} pages)",
		meta={"pages": pages, "started": str(started)},
		event="publish",
	)
	publish_progress(import_name, 100, "Published", status="Published")
	return import_name

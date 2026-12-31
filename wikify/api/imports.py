from __future__ import annotations

from typing import TYPE_CHECKING

import frappe
import tenacity
from frappe import _
from frappe.utils import cint, cstr, now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from wikify.api.permission import (
	assert_readable,
	can_edit_wiki_space,
	wiki_space_readers,
)
from wikify.document_list import list_documents
from wikify.engine import estimate, remaining, spend
from wikify.engine.generate import count_wiki_pages, publish_wiki
from wikify.engine.review import ReviewQueue
from wikify.jobs import cancel, stalled
from wikify.jobs._util import (
	IMPORT_JOB_TIMEOUT,
	announce_imports_changed,
	count_jobs_ahead,
	import_job_id,
	log,
	publish_progress,
	start_import_run,
)
from wikify.source_pdf import (
	assert_importable,
	count_pages,
	discard_uploads,
	find_copies,
	find_own_uploads,
	save_upload,
)

if TYPE_CHECKING:
	from frappe.core.doctype.file.file import File

MAX_BATCH = 25
PAGE_SIZE = 50
# Starts that run together share one number series, and each save can make all the others start over.
MAX_TRIES = 5


def _start(files: list[dict], project: str) -> list[str]:
	if any(not isinstance(f.get("request_key"), str | None) for f in files):
		frappe.throw(_("A request_key must be text."))
	return _find_or_create_imports(files, project)


def _start_over(_retry_state) -> None:
	# Another start was saved first. Only a new transaction sees it.
	frappe.db.rollback()
	frappe.clear_messages()


_when_another_was_first = tenacity.retry(
	retry=tenacity.retry_if_exception_type((frappe.UniqueValidationError, frappe.QueryDeadlockError)),
	stop=tenacity.stop_after_attempt(MAX_TRIES),
	wait=tenacity.wait_random(0, 0.2),
	before_sleep=_start_over,
	reraise=True,
)


@_when_another_was_first
def _find_or_create_imports(files: list[dict], project: str) -> list[str]:
	names = _find_started([f["request_key"] for f in files if f.get("request_key")])
	new = [f for f in files if f.get("request_key") not in names]
	if new:
		spend.assert_allowed()
	for file in new:
		assert_importable(file["file_url"])
	started = []
	for file in files:
		key = file.get("request_key")
		name = names.get(key) or _create_import(file["file_url"], file.get("title"), project, key)
		if key:
			names[key] = name
		started.append(name)
	return started


def _find_started(request_keys: list[str]) -> dict[str, str]:
	if not request_keys:
		return {}
	rows = frappe.get_all(
		"Wikify Import",
		filters={"request_key": ["in", request_keys], "owner": frappe.session.user},
		fields=["request_key", "name"],
	)
	return {row.request_key: row.name for row in rows}


def _create_import(pdf_file_url: str, title: str, project: str, request_key: str | None) -> str:
	imp = frappe.new_doc("Wikify Import")
	file_title = pdf_file_url.rsplit("/", 1)[-1].removesuffix(".pdf")
	imp.import_title = cstr(title).strip() or file_title.strip() or _("Untitled")
	imp.pdf = pdf_file_url
	imp.project = project
	imp.status = "Processing"
	imp.stage_label = "Queued"
	imp.request_key = request_key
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
		run_id=start_import_run(import_name),
		# A free worker starts within milliseconds, before the request has saved the import.
		enqueue_after_commit=True,
	)


@frappe.whitelist(methods=["GET"])
def list_imports(project: str, search: str = "", status: str = "", limit: int = PAGE_SIZE) -> dict:
	"""The newest `limit` documents of a project that match, and how many match in all. A longer list
	is one request with a higher `limit`, because every step of a job moves its document to the top."""
	assert_readable(project)
	return list_documents(project, search, status, max(cint(limit), 1))


@frappe.whitelist(methods=["POST"])
def upload_pdf() -> File:
	"""Frappe's `upload_file` receives the file and calls this as its `method`."""
	frappe.has_permission("Wikify Import", "create", throw=True)
	content = getattr(frappe.local, "uploaded_file", None)
	if content is None:
		frappe.throw(_("No file was uploaded."))
	return save_upload(frappe.local.uploaded_filename, content)


@frappe.whitelist(methods=["GET"])
def preview_uploads(files: list[str] | str, project: str | None = None) -> dict:
	"""What the user should know before an import starts: the pages of each upload, a document of the
	project that was made from the same PDF, and what the AI work will probably cost."""
	frappe.has_permission("Wikify Import", "create", throw=True)
	uploads = find_own_uploads(_file_names(files))
	copies = find_copies(uploads, project) if project else {}
	pages = {upload.name: count_pages(upload) for upload in uploads}
	return {
		"files": {
			upload.name: {"pages": pages[upload.name], "copy": copies.get(upload.content_hash)}
			for upload in uploads
		},
		"pages": sum(pages.values()),
		"estimate": estimate.for_pages(sum(pages.values())),
	}


@frappe.whitelist(methods=["POST"])
def discard_files(files: list[str] | str) -> None:
	"""Delete uploads that the user took back. A file that an import uses is kept."""
	frappe.has_permission("Wikify Import", "create", throw=True)
	discard_uploads(_file_names(files))


def _file_names(files: list[str] | str) -> list[str]:
	names = frappe.parse_json(files)
	if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
		frappe.throw(_("files must be a list of File names."))
	if len(names) > MAX_BATCH:
		frappe.throw(_("Send at most {0} files at a time.").format(MAX_BATCH))
	return names


@frappe.whitelist(methods=["POST"])
def start_import(pdf_file_url: str, title: str, project: str, request_key: str | None = None) -> str:
	"""A second call with the same `request_key` returns the import of the first one."""
	frappe.has_permission("Wikify Import", "create", throw=True)
	return _start([{"file_url": pdf_file_url, "title": title, "request_key": request_key}], project)[0]


@frappe.whitelist(methods=["POST"])
def start_imports(files: list[dict] | str, project: str) -> list[str]:
	"""A file with the `request_key` of an earlier call returns the import of that call."""
	frappe.has_permission("Wikify Import", "create", throw=True)
	if isinstance(files, str):
		files = frappe.parse_json(files)
	if not files:
		frappe.throw(_("No files to import."))
	if len(files) > MAX_BATCH:
		frappe.throw(f"Import at most {MAX_BATCH} PDFs at a time (got {len(files)}).")

	if any(not f.get("file_url") or not isinstance(f["file_url"], str) for f in files):
		frappe.throw(_("Every file needs a file_url."))

	names = _start(files, project)
	# The first event of a job can take minutes when the queue is busy.
	announce_imports_changed(project, after_commit=True)
	return names


@frappe.whitelist(methods=["POST"])
def retry(import_name: str) -> str:
	imp = frappe.get_doc("Wikify Import", import_name, for_update=True)
	imp.check_permission("write")
	if imp.status != "Failed":
		frappe.throw(_("Only a failed import can be retried."))
	spend.assert_allowed()
	job_id = import_job_id(import_name)
	stalled.clear_dead_job(job_id)
	if cancel.is_stopping(imp):
		frappe.throw(_("Wikify is still finishing the pages it was reading. Try again in a moment."))
	if is_job_enqueued(job_id):
		frappe.throw(_("This import is already being processed."))
	imp.db_set(
		{
			"status": "Processing",
			"stage_label": "Queued",
			"stage_key": None,
			"stage_progress": 0,
			"expected_end": None,
			"error": None,
			"traceback": None,
			# Cleared so the page can tell a queued retry from a running one.
			"started_at": None,
			"completed_at": None,
		}
	)
	_enqueue_parse(import_name)
	log(import_name, "info", "parse", "Retrying the import", event="import.retry")
	return import_name


@frappe.whitelist(methods=["POST"])
def cancel_import(import_name: str) -> None:
	"""Stop a queued or running import. The finished pages stay, and `retry` goes on from them."""
	imp = _lock_import(import_name)
	imp.check_permission("write")
	if imp.status != "Processing":
		frappe.throw(_("This import is not running any more."))
	cancel.cancel(imp)


@_when_another_was_first
def _lock_import(import_name: str):
	return frappe.get_doc("Wikify Import", import_name, for_update=True)


@frappe.whitelist(methods=["GET"])
def get_remaining_work(import_name: str) -> dict:
	"""What a waiting or stopped import still has to do, and what it waits for."""
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("read")
	is_waiting = imp.status == "Processing" and not imp.started_at
	return {
		"pages": remaining.count_pages_left(imp),
		"jobs_ahead": count_jobs_ahead(import_name) if is_waiting else None,
		"is_stopping": cancel.is_stopping(imp),
	}


@frappe.whitelist(methods=["POST"])
def check_stalled(import_name: str) -> bool:
	"""Mark the import failed if its job is gone. The page calls this when it opens."""
	frappe.get_doc("Wikify Import", import_name).check_permission("write")
	return stalled.check_import(import_name)


@frappe.whitelist(methods=["GET"])
def get_publish_summary(import_name: str) -> dict:
	"""What the reviewer confirms before publishing. Has the same access checks as `publish`."""
	imp = _get_publishable_import(import_name)
	queue = ReviewQueue(imp.source_document)
	space = frappe.db.get_value("Wiki Space", imp.wiki_space, ["space_name", "route"], as_dict=True)
	return {
		"space_name": space.space_name,
		"route": space.route,
		"readers": wiki_space_readers(imp.wiki_space),
		"pages": count_wiki_pages(imp.wiki_space),
		"open": len(queue.open),
		"blocks": [spot["id"] for spot in queue.blocking],
	}


@frappe.whitelist(methods=["POST"])
def publish(import_name: str, accepted_blocks: list[str] | str | None = None) -> str:
	"""`accepted_blocks` are the ids of the blocking spots the reviewer agreed to publish with."""
	imp = _get_publishable_import(import_name)
	blocks = {spot["id"] for spot in ReviewQueue(imp.source_document).blocking}
	if blocks - set(frappe.parse_json(accepted_blocks or [])):
		frappe.throw(
			_("Spots that block publishing: {0}. Check them, then publish again.").format(len(blocks)),
			title=_("Not published"),
		)

	started = now_datetime()
	pages = publish_wiki(imp.wiki_space)
	message = f"Published the wiki ({pages} pages)"
	if blocks:
		message += f" with blocking spots open: {len(blocks)}"
	log(
		import_name,
		"info",
		"generate",
		message,
		meta={"pages": pages, "started": str(started)},
		event="publish",
	)
	publish_progress(import_name, 100, "Published", status="Published")
	return import_name


def _get_publishable_import(import_name: str):
	imp = frappe.get_doc("Wikify Import", import_name)
	imp.check_permission("write")
	assert_readable(imp.project, imp.source_document)
	if imp.status != "In Review" or not imp.wiki_space:
		frappe.throw(_("Only a document in review with a draft wiki can be published."))
	if not can_edit_wiki_space(imp.wiki_space):
		frappe.throw(_("You are not allowed to change this wiki."), frappe.PermissionError)
	return imp

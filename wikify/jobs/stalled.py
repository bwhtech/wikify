from __future__ import annotations

import os
import socket

import frappe
from frappe.utils import add_to_date, now_datetime
from frappe.utils.background_jobs import get_job, get_job_status, get_redis_conn
from rq.job import JobStatus

from wikify.jobs._util import import_job_id, log, publish_progress

RUNNING = {"status": ("in", ("Processing",))}
# Running jobs bump `modified` with every progress tick; this grace also covers a just-enqueued job.
STALLED_AFTER_MINUTES = 10
STALLED_ERROR = "The background job stopped before it finished. Retry continues from where it stopped."
STALLED_FIELDS = ["name", "stage_progress", "wiki_space", "modified"]
LIVE_JOB_STATUSES = (JobStatus.QUEUED, JobStatus.STARTED)
ENDED_JOB_STATUSES = (JobStatus.FINISHED, JobStatus.FAILED, JobStatus.STOPPED, JobStatus.CANCELED)


def fail_stalled_imports() -> None:
	for row in frappe.get_all("Wikify Import", filters=RUNNING, fields=STALLED_FIELDS, limit_page_length=0):
		fail_if_stalled(row)


def check_import(import_name: str) -> bool:
	"""Run the same check for one import, so a dead job shows as failed even where the scheduler
	is off. Returns True when the import was marked failed."""
	row = frappe.db.get_value("Wikify Import", {"name": import_name, **RUNNING}, STALLED_FIELDS, as_dict=True)
	return bool(row) and fail_if_stalled(row)


def fail_if_stalled(row) -> bool:
	if not is_stalled(row):
		return False
	frappe.db.set_value("Wikify Import", row.name, "error", STALLED_ERROR)
	status = "In Review" if row.wiki_space else "Failed"
	publish_progress(row.name, row.stage_progress, "Background job stopped", status=status)
	log(row.name, "error", "parse", STALLED_ERROR, meta={"error": STALLED_ERROR}, event="import.error")
	return True


def _worker_is_dead(job) -> bool:
	if not job.worker_name:
		return False
	conn = get_redis_conn()
	data = conn.hgetall(f"rq:worker:{job.worker_name}")
	if not data:
		return True
	current_job = (data.get(b"current_job") or b"").decode()
	if current_job != job.id:
		return True
	host = (data.get(b"hostname") or b"").decode()
	pid_raw = (data.get(b"pid") or b"").decode()
	if host == socket.gethostname() and pid_raw.isdigit():
		try:
			os.kill(int(pid_raw), 0)
		except ProcessLookupError:
			return True
		except PermissionError:
			return False
	return False


def clear_dead_job(job_id: str) -> bool:
	job = get_job(job_id)
	if not job or job.get_status() != JobStatus.STARTED or not _worker_is_dead(job):
		return False
	conn = get_redis_conn()
	if job.worker_name:
		worker_key = f"rq:worker:{job.worker_name}"
		conn.srem("rq:workers", worker_key)
		conn.delete(worker_key)
	job.delete(remove_from_queue=True)
	return True


def is_stalled(row) -> bool:
	# A job can crash before its own handler runs (e.g. a worker on stale code), so skip the grace.
	job_id = import_job_id(row.name)
	job_status = get_job_status(job_id)
	if job_status in ENDED_JOB_STATUSES:
		return True
	if job_status == JobStatus.STARTED:
		return clear_dead_job(job_id)
	if job_status in LIVE_JOB_STATUSES:
		return False
	return row.modified < add_to_date(now_datetime(), minutes=-STALLED_AFTER_MINUTES)

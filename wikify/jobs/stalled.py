from __future__ import annotations

import contextlib
import os
import socket

import frappe
from frappe.utils import add_to_date, now_datetime
from frappe.utils.background_jobs import get_job, get_job_status, get_redis_conn
from rq.exceptions import InvalidJobOperation
from rq.job import JobStatus

from wikify.jobs._util import import_job_id, invalidate_import_run, log, publish_progress

RUNNING = {"status": ("in", ("Processing",))}
# Running jobs bump `modified` with every progress tick; this grace also covers a just-enqueued job.
STALLED_AFTER_MINUTES = 10
STALLED_ERROR = "The background job stopped before it finished. Retry continues from where it stopped."
STALLED_FIELDS = ["name", "stage_progress", "wiki_space", "modified"]
LIVE_JOB_STATUSES = (JobStatus.QUEUED, JobStatus.STARTED)
ENDED_JOB_STATUSES = (JobStatus.FAILED, JobStatus.STOPPED, JobStatus.CANCELED)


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
	try:
		current = frappe.db.get_value(
			"Wikify Import",
			row.name,
			["name", "status", "wiki_space", "stage_progress", "modified"],
			as_dict=True,
			for_update=True,
		)
	except frappe.QueryDeadlockError:
		return False
	if not current or current.status != "Processing" or not is_stalled(current):
		return False
	clear_dead_job(import_job_id(row.name))
	invalidate_import_run(row.name)
	frappe.db.set_value("Wikify Import", row.name, "error", STALLED_ERROR)
	status = "In Review" if current.wiki_space else "Failed"
	publish_progress(row.name, current.stage_progress, "Background job stopped", status=status)
	log(row.name, "error", "parse", STALLED_ERROR, meta={"error": STALLED_ERROR}, event="import.error")
	return True


def _worker_state(job) -> str:
	if not job.worker_name:
		return "alive"
	conn = get_redis_conn()
	data = conn.hgetall(f"rq:worker:{job.worker_name}")
	if not data:
		return "worker_dead"
	host = (data.get(b"hostname") or b"").decode()
	pid_raw = (data.get(b"pid") or b"").decode()
	if host == socket.gethostname() and pid_raw.isdigit():
		try:
			os.kill(int(pid_raw), 0)
		except ProcessLookupError:
			return "worker_dead"
		except PermissionError:
			pass
	current_job = (data.get(b"current_job") or b"").decode()
	if current_job != job.id:
		try:
			if job.get_status(refresh=True) != JobStatus.STARTED:
				return "alive"
		except InvalidJobOperation:
			return "alive"
		return "job_orphaned"
	return "alive"


def clear_dead_job(job_id: str) -> bool:
	job = get_job(job_id)
	if not job or job.get_status(refresh=False) != JobStatus.STARTED:
		return False
	state = _worker_state(job)
	if state == "alive":
		return False
	if state == "worker_dead" and job.worker_name:
		conn = get_redis_conn()
		worker_key = f"rq:worker:{job.worker_name}"
		conn.srem("rq:workers", worker_key)
		conn.delete(worker_key)
	with contextlib.suppress(InvalidJobOperation):
		job.delete(remove_from_queue=True)
	return True


def is_stalled(row) -> bool:
	# A job can crash before its own handler runs (e.g. a worker on stale code), so skip the grace.
	job_id = import_job_id(row.name)
	job_status = get_job_status(job_id)
	if job_status in ENDED_JOB_STATUSES:
		return True
	if job_status == JobStatus.STARTED:
		job = get_job(job_id)
		return bool(
			job and job.get_status(refresh=False) == JobStatus.STARTED and _worker_state(job) != "alive"
		)
	if job_status in LIVE_JOB_STATUSES:
		return False
	return row.modified < add_to_date(now_datetime(), minutes=-STALLED_AFTER_MINUTES)

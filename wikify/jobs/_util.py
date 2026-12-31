"""Background-job helpers: stream progress + log lines to the SPA over realtime.

Two channels (see 03-backend-plan):
- `wikify_import_progress` — coarse percent + stage label (drives <Progress>).
- `wikify_import_log` — tells the Activity tab that the import has a new Import Log Entry.

Both go to the room of the import, because Frappe lets every reader of a DocType into the room of
the DocType, also when they may not read that document.
"""

from __future__ import annotations

import json
from datetime import datetime

import frappe
from frappe.database.database import savepoint
from frappe.realtime import get_doc_room
from frappe.utils.background_jobs import get_job
from redis.exceptions import ConnectionError as RedisConnectionError
from rq.job import JobStatus

from wikify.errors import reader_message

IMPORT_JOB_TIMEOUT = 6 * 60 * 60
LOG_SEQ_TTL = 24 * 60 * 60
# A script, because a counter that is lost between two commands would restart at 1.
NEXT_IF_COUNTING = """
if redis.call("EXPIRE", KEYS[1], ARGV[1]) == 1 then return redis.call("INCR", KEYS[1]) end
"""


class SupersededRunError(Exception):
	pass


def import_job_id(import_name: str) -> str:
	return f"wikify_import:{import_name}"


def count_jobs_ahead(import_name: str) -> int | None:
	"""Jobs that wait in the same queue before this import. None when it does not wait there."""
	job = get_job(import_job_id(import_name))
	return job.get_position() if job and job.get_status(refresh=False) == JobStatus.QUEUED else None


def start_import_run(import_name: str) -> str:
	"""Make a new run the only one that may save to this import."""
	run_id = frappe.generate_hash(length=10)
	if frappe.db.exists("Import Run", {"import": import_name}):
		frappe.db.set_value("Import Run", {"import": import_name}, "run_id", run_id)
	else:
		run = frappe.new_doc("Import Run", run_id=run_id, **{"import": import_name})
		run.insert(ignore_permissions=True)
	return run_id


def stop_import_run(import_name: str) -> None:
	frappe.db.set_value("Import Run", {"import": import_name}, "run_id", None)


def commit_run() -> None:
	"""In an import job, save only while its run is still the current one of the import."""
	if owner := frappe.flags.wikify_import_run:
		lock_current_run(*owner)
	frappe.db.commit()  # shows while the job runs; nosemgrep: frappe-manual-commit


def lock_current_run(import_name: str, run_id: str) -> None:
	"""The lock is held until the commit, so a new run cannot start between the check and the commit."""
	try:
		current = frappe.db.get_value("Import Run", {"import": import_name}, "run_id", for_update=True)
	except frappe.QueryDeadlockError:
		# MariaDB can refuse the lock when a new run was saved after this transaction began.
		frappe.db.rollback()
		if frappe.db.get_value("Import Run", {"import": import_name}, "run_id") == run_id:
			raise
		current = None
	if current != run_id:
		# Before the error, because the job then waits for its open AI reads, and a retry needs the lock.
		frappe.db.rollback()
		raise SupersededRunError(f"Run {run_id} of import {import_name} was replaced or stopped")


def project_context(import_doc) -> str:
	"""The owning project's steering `context_prompt` (blank when unset).

	Resolved once per job from `import.project` and threaded into the engine's LLM
	prompts — keeps the engine pure (string in, no DocType reads for context).
	See 0.2/01-project-hierarchy → *Where the context prompt threads*.
	"""
	if not import_doc.project:
		return ""
	return frappe.db.get_value("Wikify Project", import_doc.project, "context_prompt") or ""


def publish_progress(
	import_name: str,
	percent: float,
	label: str,
	status: str | None = None,
	persist: bool = True,
	step: str | None = None,
	expected_end: datetime | None = None,
) -> None:
	"""Persist + broadcast progress so both live listeners and refetches agree."""
	values = {
		"stage_progress": percent,
		"stage_label": label,
		"stage_key": step,
		"expected_end": expected_end,
	}
	if persist:
		frappe.db.set_value("Wikify Import", import_name, {**values, "status": status} if status else values)
		commit_run()

	payload = {
		"import": import_name,
		"percent": percent,
		"stage_label": label,
		"stage_key": step,
		"expected_end": expected_end and str(expected_end),
	}
	if status:
		payload["status"] = status
	frappe.publish_realtime(
		"wikify_import_progress", payload, room=get_doc_room("Wikify Import", import_name)
	)
	project = status and frappe.db.get_value("Wikify Import", import_name, "project")
	if project:
		announce_imports_changed(project)


def announce_imports_changed(project: str, after_commit: bool = False) -> None:
	# Empty, because a reader of the project may not read every import in it.
	frappe.publish_realtime(
		"wikify_project_imports_changed",
		room=get_doc_room("Wikify Project", project),
		after_commit=after_commit,
	)


def save_failure(imp, error: Exception) -> str:
	"""Keep the traceback for admins and managers, and a plain message for every reader."""
	message = reader_message(error)
	imp.db_set({"error": message, "traceback": frappe.get_traceback()})
	return message


def start_run() -> str:
	"""Group the log lines of this job into one run on the Activity tab."""
	frappe.flags.wikify_run = frappe.generate_hash(length=10)
	return frappe.flags.wikify_run


def next_log_seq(import_name: str) -> int:
	key = frappe.cache.make_key(f"wikify_import_log_seq:{import_name}")
	try:
		seq = frappe.cache.eval(NEXT_IF_COUNTING, 1, key, LOG_SEQ_TTL)
		if seq is not None:
			return seq
		last = last_log_seq(import_name)
		with frappe.cache.pipeline(transaction=True) as pipe:
			return pipe.set(key, last, nx=True).expire(key, LOG_SEQ_TTL).incr(key).execute()[-1]
	except RedisConnectionError:
		return last_log_seq(import_name) + 1


def last_log_seq(import_name: str) -> int:
	last = frappe.db.get_value(
		"Import Log Entry", {"import": import_name}, "idx_seq", order_by="idx_seq desc"
	)
	return -1 if last is None else last


def log(
	import_name: str,
	level: str,
	stage: str,
	message: str,
	meta: dict | None = None,
	event: str | None = None,
	commit: bool = True,
) -> None:
	"""Append an Import Log Entry and stream it live. `event` is the stable key the
	Activity tab folds on. The message is kept for the raw log. Pass `commit=False` when the
	line belongs to a change that must not be saved in part."""
	meta = {**(meta or {}), "event": event}
	if frappe.flags.wikify_run:
		meta["run"] = frappe.flags.wikify_run
	if frappe.flags.wikify_chat:
		meta["chat"] = frappe.flags.wikify_chat
	insert_log_entry(import_name, level=level, stage=stage, message=message, details=json.dumps(meta))
	if commit:
		commit_run()

	# nosemgrep
	frappe.publish_realtime(
		"wikify_import_log",
		{"import": import_name},
		room=get_doc_room("Wikify Import", import_name),
		after_commit=not commit,
	)


def insert_log_entry(import_name: str, **values) -> None:
	seq = next_log_seq(import_name)
	while True:
		entry = frappe.new_doc("Import Log Entry", idx_seq=seq, **{"import": import_name}, **values)
		with savepoint(catch=frappe.UniqueValidationError):
			entry.insert(ignore_permissions=True)
			return
		frappe.clear_last_message()
		# Without Redis, this transaction may not see the line that took the number.
		seq = max(seq + 1, next_log_seq(import_name))


ENGINE_EVENTS = {
	"parse.cached": ("info", "parse", lambda meta: f"Reused {meta['pages']} parsed pages from earlier"),
	"remediate.cached": (
		"info",
		"remediate",
		lambda meta: f"Reused {meta['pages']} improved pages from earlier",
	),
	"sections.done": ("info", "parse", lambda meta: f"Built {meta['sections']} sections"),
	"sections.cached": ("info", "parse", lambda meta: f"Reused {meta['sections']} sections from earlier"),
	"tags.start": ("info", "tag", lambda meta: f"Tagging {meta['sections']} sections"),
	"tags.progress": ("info", "tag", lambda meta: f"Tagged {meta['done']}/{meta['total']} sections"),
	"tags.done": (
		"info",
		"tag",
		lambda meta: (
			f"Tagged {meta['tagged']}/{meta['sections']} sections "
			f"({len(meta.get('by_tag') or {})} tags, {meta.get('created', 0)} new)"
		),
	),
	"tags.cached": ("info", "tag", lambda meta: f"Reused tags for {meta['sections']} sections from earlier"),
	"tags.error": ("warn", "tag", lambda meta: f"Could not tag sections: {meta.get('error', '')}"),
	"tags.skipped": ("warn", "tag", lambda _meta: "Section tagging skipped: no OPENROUTER_KEY"),
}


def log_remediated_page(
	import_name, page_no, total, method, adopted, base_c, new_c, metrics, vision_failed
) -> None:
	"""The `page_cb` of `remediate_pdf`."""
	cost = sum(m["cost"] for m in metrics if m.get("cost")) or None
	delta = round((new_c or 0) - (base_c or 0), 3)
	verb = "adopted" if adopted else "kept baseline"
	meta = {
		"page_no": page_no,
		"total": total,
		"method": method,
		"adopted": adopted,
		"before": base_c,
		"after": new_c,
		"delta": delta,
		"vision_failed": vision_failed,
	}
	suffix = f" — {method} {verb} ({base_c}→{new_c}, Δ{delta:+.3f})"
	if cost:
		meta["cost"] = cost
		suffix += f" (${cost:.4f})"
	log(import_name, "info", "remediate", f"Page {page_no}{suffix}", meta, "remediate.page")


def log_engine_event(import_name: str, event: str, meta: dict) -> None:
	"""The `event_cb` the engine's section tail calls."""
	level, stage, message = ENGINE_EVENTS[event]
	log(import_name, level, stage, message(meta), meta=meta, event=event)

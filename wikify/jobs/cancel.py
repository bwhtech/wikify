"""Stop an import that a person does not want any more."""

from __future__ import annotations

from contextlib import suppress

from frappe.utils.background_jobs import get_job, is_job_enqueued
from rq.exceptions import InvalidJobOperation
from rq.job import JobStatus

from wikify.jobs._util import import_job_id, log, publish_progress, stop_import_run
from wikify.jobs.stalled import clear_dead_job

CANCELLED = "cancelled"


def cancel(imp) -> None:
	"""The caller holds the lock of the import, so its job cannot finish in between.

	A running job is not killed, because some workers run their jobs in the web process. It cannot
	save any more, so it stops at its next page. The reads that are open then are paid for and lost."""
	stop_import_run(imp.name)
	log(imp.name, "info", "parse", "The import was cancelled", event="import.cancel", commit=False)
	# Like a job that fails: with a draft wiki there is something to review.
	status = "In Review" if imp.wiki_space else "Failed"
	publish_progress(imp.name, imp.stage_progress, "Cancelled", status=status, step=CANCELLED)
	remove_job(import_job_id(imp.name))


def is_stopping(imp) -> bool:
	"""The job of a cancelled import can still wait for its open reads. A new job with the same id
	would be lost, so a retry or a new import of the same name has to wait for it."""
	if imp.status != "Failed" or imp.stage_key != CANCELLED:
		return False
	job_id = import_job_id(imp.name)
	clear_dead_job(job_id)
	return is_job_enqueued(job_id)


def remove_job(job_id: str) -> None:
	job = get_job(job_id)
	if job and job.get_status(refresh=False) == JobStatus.QUEUED:
		# A worker can take and end the job at this moment. It saves nothing, because its run is stopped.
		with suppress(InvalidJobOperation):
			job.delete()
	else:
		clear_dead_job(job_id)

from __future__ import annotations

import time

import frappe
from frappe import _
from frappe.utils.data import cint, sbool

from wikify.api.permission import (
	assert_readable,
	documents_in_projects,
	readable_projects,
)
from wikify.rag import index as rag_index
from wikify.rag import search as rag_search

DEFAULT_LIMIT = 8
MAX_LIMIT = 100


def clamped_limit(limit) -> int:
	return min(cint(limit) or DEFAULT_LIMIT, MAX_LIMIT)


@frappe.whitelist()
def search(
	query: str,
	project: str | None = None,
	source_document: str | None = None,
	limit: int = 8,
	mode: str = "hybrid",
	rerank: bool = False,
) -> dict:
	query = (query or "").strip()
	if not query:
		frappe.throw(_("Enter something to search for."))
	assert_readable(project, source_document)

	started = time.monotonic()
	hits = rag_search.search(
		query,
		project=project,
		source_document=source_document,
		limit=clamped_limit(limit),
		mode=mode,
		use_reranker=sbool(rerank),
		allowed_projects=readable_projects(),
	)
	return {
		"hits": [hit.as_dict() for hit in hits],
		"took_ms": int((time.monotonic() - started) * 1000),
		"mode": mode,
	}


@frappe.whitelist()
def index_status(project: str | None = None) -> dict:
	assert_readable(project)
	projects = [project] if project else readable_projects()
	totals = rag_index.index_stats(projects)
	totals["stale"] = is_stale(projects, totals["indexed_at"])
	return totals


def is_stale(projects: list[str], indexed_at) -> bool:
	if not indexed_at:
		return True
	if not projects:
		return False
	filters = {
		"modified": [">", indexed_at],
		"source_document": ["in", documents_in_projects(projects)],
	}
	return bool(frappe.get_all("Source Section", filters=filters, limit=1, pluck="name"))


@frappe.whitelist(methods=["POST"])
def reindex(project: str) -> dict:
	if not frappe.has_permission("Wikify Project", ptype="write", doc=project):
		frappe.throw(_("You are not allowed to reindex {0}.").format(project), frappe.PermissionError)
	job = frappe.enqueue(
		"wikify.rag.index.rebuild_project",
		queue="long",
		timeout=3600,
		project=project,
	)
	frappe.local.response["http_status_code"] = 202
	return {"job": job.id}

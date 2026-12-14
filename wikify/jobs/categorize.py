"""Sort an import into category values: a step of the parse job, and its own job for
Suggest again and Sort existing documents."""

from __future__ import annotations

import json

import frappe

from wikify.engine import llm, settings, store
from wikify.engine.categorize import FilterSpec, build_outline, build_sample, suggest
from wikify.jobs._util import IMPORT_JOB_TIMEOUT, log, project_context, start_run


def job_id(import_name: str) -> str:
	return f"wikify_categorize:{import_name}"


def enqueue(import_name: str) -> None:
	frappe.enqueue(
		"wikify.jobs.categorize.run",
		queue="long",
		timeout=IMPORT_JOB_TIMEOUT,
		job_id=job_id(import_name),
		deduplicate=True,
		enqueue_after_commit=True,
		import_name=import_name,
	)


def run(import_name: str) -> None:
	start_run()
	categorize(import_name)


def enqueue_sort_existing() -> None:
	frappe.enqueue(
		"wikify.jobs.categorize.sort_existing",
		queue="long",
		timeout=IMPORT_JOB_TIMEOUT * 10,
		job_id="wikify_sort_existing",
		deduplicate=True,
		enqueue_after_commit=True,
	)


def sort_existing() -> None:
	"""One import at a time, so a large library does not fill every worker."""
	for import_name in unsorted_imports():
		start_run()
		categorize(import_name)


def unsorted_imports() -> list[str]:
	sorted_imports = frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": "Wikify Import", "added_by": "Wikify"},
		pluck="parent",
		distinct=True,
	)
	return frappe.get_all(
		"Wikify Import",
		filters={
			"source_document": ["is", "set"],
			"status": ["!=", "Processing"],
			"name": ["not in", sorted_imports or [""]],
		},
		order_by="creation asc",
		pluck="name",
	)


def categorize(import_name: str) -> None:
	"""Never raises: a failure is logged and the caller carries on."""
	imp = frappe.get_doc("Wikify Import", import_name)
	log(import_name, "info", "categorize", "Sorting into categories", event="categorize.start")
	frappe.db.savepoint("categorize")
	try:
		if not llm.has_openrouter():
			raise RuntimeError("No model key is set up")
		llm.reset_metrics()
		suggestion = suggest(
			imp.import_title,
			*document_text(imp.source_document),
			[FilterSpec(**row) for row in store.get_category_filters()],
			call_model,
			project_context(imp),
		)
		picks = store.apply_picks(import_name, suggestion.picks)
		cost = sum(metric["cost"] for metric in llm.get_metrics() if metric.get("cost"))
		if cost:
			store.add_document_cost(imp.source_document, cost)
	except Exception as error:
		frappe.db.rollback(save_point="categorize")
		frappe.log_error(f"Wikify categorize failed for {import_name}")
		log(
			import_name,
			"warn",
			"categorize",
			"Could not sort into categories",
			meta={"error": str(error) or type(error).__name__},
			event="categorize.error",
		)
		return
	new = sum(pick["is_new"] for pick in picks)
	log(
		import_name,
		"info",
		"categorize",
		f"Sorted into categories: {len(picks)} values, {new} new",
		meta={"picks": picks, "skipped": suggestion.skipped, "cost": cost or None},
		event="categorize.done",
	)


def document_text(source_document: str) -> tuple[str, str]:
	sections = store.get_categorize_sections(source_document)
	top = [section for section in sections if not section.parent_source_section]
	pages = store.get_canonical_pages(source_document)
	return build_outline(sections), build_sample(pages, top)


def call_model(prompt: str) -> str:
	response = llm.chat_completion(
		settings.get("outline_model"),
		[{"role": "user", "content": prompt}],
		label="categorize",
		response_format={"type": "json_object"},
		max_tokens=4096,
		timeout=300,
	)
	return response["choices"][0]["message"]["content"] or json.dumps({"picks": []})

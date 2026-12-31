from __future__ import annotations

from collections.abc import Callable

import frappe

from wikify.engine import generate_wiki
from wikify.engine.loader.wiki import slugify
from wikify.jobs._util import log, publish_progress, save_failure, start_run


def free_space_route(title: str) -> str:
	base = slugify(title)[:100].strip("-") or "wiki"
	route, n = base, 1
	while frappe.db.exists("Wiki Space", {"route": route}):
		n += 1
		route = f"{base}-{n}"
	return route


def build_draft(imp, stage_cb: Callable[[str], None] | None = None) -> dict:
	space = imp.wiki_space or frappe.db.get_value("Source Document", imp.source_document, "wiki_space")
	if space and frappe.db.exists("Wiki Space", space):
		target = {"wiki_space": space}
	else:
		target = {"new_space": {"space_name": imp.import_title, "route": free_space_route(imp.import_title)}}
	result = generate_wiki(imp.source_document, stage_cb=stage_cb, **target)
	imp.db_set("wiki_space", result["space"])
	log(
		imp.name,
		"info",
		"generate",
		f"Draft wiki built: {result['pages']} pages, {result['groups']} groups, "
		f"{result['links']} page refs linked",
		meta={
			"space": result["space"],
			"space_route": result["space_route"],
			"pages": result["pages"],
			"groups": result["groups"],
		},
		event="build.done",
	)
	return result


def run(import_name: str) -> None:
	imp = frappe.get_doc("Wikify Import", import_name)
	start_run()
	try:
		publish_progress(import_name, 97, "Building wiki", status="Processing", step="build")
		build_draft(imp, stage_cb=lambda label: publish_progress(import_name, 97, label, step="build"))
		imp.db_set({"error": None, "traceback": None})
		publish_progress(import_name, 100, "Ready for review", status="In Review")
	except Exception as error:
		message = save_failure(imp, error)
		frappe.db.commit()
		log(
			import_name,
			"error",
			"generate",
			"Building the wiki failed. See the error on the import.",
			meta={"error": message},
			event="build.error",
		)
		status = "In Review" if imp.wiki_space else "Failed"
		publish_progress(import_name, 100, "Building the wiki failed", status=status)
		raise

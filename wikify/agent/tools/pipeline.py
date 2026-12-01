"""Pipeline tools (0.2 Slice 14) — re-run the existing classify / generate jobs.

  - `reclassify` — re-tag the whole section tree (re-run classification after manual
    edits). Reuses `jobs/classify.py`.
  - `regenerate_wiki` — rebuild the draft wiki from the section tree while the document is
    in review. Reuses `jobs/generate.py`.

Both are document-wide and **confirm-gated** (the loop holds them for a UI confirm card);
they enqueue the real jobs, which stream their own progress on the import.
"""

from __future__ import annotations

import frappe
from frappe import _

from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.jobs._util import IMPORT_JOB_TIMEOUT, import_job_id


def _reclassify(ctx: Ctx, args: dict) -> str:
	import_name = ctx.default_import(args.get("source_document"))
	if not import_name:
		return _("No document specified. Open a document or pass `source_document`.")
	frappe.enqueue("wikify.jobs.classify.run", queue="long", timeout=1800, import_name=import_name)
	return _("Enqueued a reclassification of {0}. The Explore tags refresh when it finishes.").format(
		import_name
	)


def _regenerate_wiki(ctx: Ctx, args: dict) -> str:
	import_name = ctx.default_import(args.get("source_document"))
	if not import_name:
		return _("No document specified. Open a document or pass `source_document`.")
	if frappe.db.get_value("Wikify Import", import_name, "status") != "In Review":
		return _("Only a document in review can rebuild its draft wiki.")
	frappe.enqueue(
		"wikify.jobs.generate.run",
		queue="long",
		timeout=IMPORT_JOB_TIMEOUT,
		job_id=import_job_id(import_name),
		import_name=import_name,
	)
	return _("Enqueued a rebuild of the draft wiki for {0}.").format(import_name)


TOOLS = [
	Tool(
		name="reclassify",
		side="server",
		description=(
			"Re-run classification on the whole document (re-tag every section). Use after "
			"tree edits change titles/groupings. Expensive — confirm with the user first."
		),
		parameters={
			"type": "object",
			"properties": {
				"source_document": {"type": "string", "description": "Omit to use the attached document."},
			},
		},
		handler=_reclassify,
		confirm=True,
	),
	Tool(
		name="regenerate_wiki",
		side="server",
		description=(
			"Rebuild the unpublished draft wiki from the section tree, picking up tree, tag and "
			"content changes. Only works while the document is in review. Confirm with the user first."
		),
		parameters={
			"type": "object",
			"properties": {
				"source_document": {"type": "string", "description": "Omit to use the attached document."},
			},
		},
		handler=_regenerate_wiki,
		confirm=True,
	),
]

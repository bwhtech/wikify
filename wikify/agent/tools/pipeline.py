"""Pipeline tool: `reclassify` re-tags every section of a document. It is confirm-gated
and enqueues `jobs/classify.py`, which streams its own progress on the import."""

from __future__ import annotations

from frappe import _

from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.jobs import classify


def _reclassify(ctx: Ctx, args: dict) -> str:
	import_name = ctx.default_import(args.get("source_document"))
	if not import_name:
		return _("Document {0} not found. Pass a Source Document or Wikify Import id.").format(
			args.get("source_document")
		)
	classify.enqueue(import_name)
	return _("Enqueued a reclassification of {0}. The Explore tags refresh when it finishes.").format(
		import_name
	)


TOOLS = [
	Tool(
		name="reclassify",
		description=(
			"Re-run classification on the whole document (re-tag every section). Use after "
			"tree edits change titles/groupings. Expensive — confirm with the user first."
		),
		parameters={
			"type": "object",
			"properties": {
				"source_document": {"type": "string", "description": "Source Document or Wikify Import id."},
			},
			"required": ["source_document"],
		},
		handler=_reclassify,
		confirm=True,
	),
]

from __future__ import annotations

import frappe
from frappe import _

from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import find_document

_BODY_LIMIT = 6000


def _truncate(text: str) -> str:
	text = text or ""
	return text if len(text) <= _BODY_LIMIT else text[:_BODY_LIMIT] + "\n… (truncated)"


def _read_page(tool_args: dict) -> str:
	source_document = find_document(tool_args.get("source_document"))
	page_no = tool_args.get("page_no")
	if page_no is None:
		return _("Provide the `page_no` to read.")
	row = frappe.db.get_value(
		"Source Page",
		{"source_document": source_document, "page_no": int(page_no)},
		["kind", "verdict", "composite", "canonical_source", "canonical_markdown", "baseline_markdown"],
		as_dict=True,
	)
	if not row:
		return _("Page {0} of {1} not found.").format(page_no, source_document)
	body = row.canonical_markdown or row.baseline_markdown or "(no markdown yet)"
	meta = [
		f"Page {page_no} of {source_document}",
		f"Kind: {row.kind or '—'}",
		f"Verdict: {row.verdict or '—'}  Composite: {row.composite if row.composite is not None else '—'}",
		f"Canonical source: {row.canonical_source or 'baseline'}",
	]
	return "\n".join(meta) + "\n\n" + _truncate(body)


TOOLS = [
	Tool(
		name="read_page",
		description="Read a page's canonical markdown, verdict, and scores.",
		parameters={
			"type": "object",
			"properties": {
				"source_document": {
					"type": "string",
					"description": "The document's id.",
				},
				"page_no": {"type": "integer", "description": "1-based page number."},
			},
			"required": ["source_document", "page_no"],
		},
		handler=_read_page,
	),
]

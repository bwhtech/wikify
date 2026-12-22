from __future__ import annotations

import frappe
from frappe import _

from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.api.permission import assert_readable

_BODY_LIMIT = 6000
HISTORY_MATCHES = 5


def _truncate(text: str) -> str:
	text = text or ""
	return text if len(text) <= _BODY_LIMIT else text[:_BODY_LIMIT] + "\n… (truncated)"


def _read_page(ctx: Ctx, args: dict) -> str:
	source_document = ctx.default_document(args.get("source_document"))
	page_no = args.get("page_no")
	if not source_document:
		return _("No document specified. Open a document or pass `source_document`.")
	if page_no is None:
		return _("Provide the `page_no` to read.")
	assert_readable(None, source_document)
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


def read_history(ctx: Ctx, args: dict) -> str:
	call_id = (args.get("call_id") or "").strip()
	query = (args.get("query") or "").strip()
	tool_name = (args.get("tool_name") or "").strip()
	if not (call_id or query or tool_name):
		return _("Pass `call_id`, `query` or `tool_name`.")
	filters = {"session": ctx.session}
	if call_id:
		filters["tool_call_id"] = call_id
	if query:
		filters["content"] = ("like", f"%{query}%")
	if tool_name:
		filters["tool_name"] = tool_name
	rows = frappe.get_all(
		"Wikify Agent Message",
		filters=filters,
		fields=["role", "tool_name", "tool_call_id", "content"],
		order_by="creation desc",
		limit=HISTORY_MATCHES,
	)
	if not rows:
		return _("No earlier message in this conversation matches.")
	return "\n\n".join(
		f"{row.role} ({row.tool_name}, call_id {row.tool_call_id}):\n{_truncate(row.content)}"
		if row.tool_name
		else f"{row.role}:\n{_truncate(row.content)}"
		for row in rows
	)


TOOLS = [
	Tool(
		name="read_page",
		side="server",
		description="Read a page's canonical markdown, verdict, and scores. Defaults to the attached document.",
		parameters={
			"type": "object",
			"properties": {
				"source_document": {
					"type": "string",
					"description": "Source Document name. Omit to use the attached document.",
				},
				"page_no": {"type": "integer", "description": "1-based page number."},
			},
			"required": ["page_no"],
		},
		handler=_read_page,
	),
	Tool(
		name="read_history",
		side="server",
		# nosemgrep
		description=(
			"Search earlier messages of this conversation, including tool results that were "
			"cleared from the history to save space. Pass the `call_id` from a cleared note, "
			"or a `query` and/or `tool_name`. Returns the newest {0} matches."
		).format(HISTORY_MATCHES),
		parameters={
			"type": "object",
			"properties": {
				"call_id": {"type": "string", "description": "Tool call id from a cleared result note."},
				"query": {"type": "string", "description": "Text to find in earlier messages."},
				"tool_name": {"type": "string", "description": "Only results of this tool."},
			},
		},
		handler=read_history,
	),
]

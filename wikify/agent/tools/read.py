from __future__ import annotations

import re
from difflib import get_close_matches

import frappe
from frappe import _

from wikify.agent.context import Ctx
from wikify.agent.registry import Tool

_BODY_LIMIT = 6000
HISTORY_MATCHES = 5
_WORD_SEPARATOR = re.compile(r"[^a-z0-9]+")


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


def _list_section_types(ctx: Ctx, args: dict) -> str:
	types = frappe.get_all(
		"Section Type",
		fields=["type_name", "label", "description", "color", "is_other"],
		order_by="is_other asc, creation asc",
	)
	if not types:
		return _("No Section Types defined yet.")
	lines = ["Section Types (taxonomy):"]
	for t in types:
		desc = f" — {t.description}" if t.description else ""
		lines.append(f"- {t.type_name} ({t.label or t.type_name}){desc}")
	return "\n".join(lines)


def search_terms(text: str) -> list[str]:
	terms = []
	for token in _WORD_SEPARATOR.split((text or "").lower()):
		if token:
			terms.append(token[:-1] if len(token) > 3 and token.endswith("s") else token)
	return terms


def matches_terms(section: dict, terms: list[str]) -> bool:
	haystack = " ".join(search_terms(f"{section.get('hierarchy_path') or ''} {section.get('title') or ''}"))
	return all(term in haystack for term in terms)


def format_section_groups(groups: list[dict]) -> str:
	lines: list[str] = []
	for group in groups:
		lines.append(f"# {group['doc_title']} ({group['source_document']})")
		for section in group["sections"]:
			pages = f" [p.{section['page_start']}-{section['page_end']}]" if section.get("page_start") else ""
			lines.append(f"  - {section['hierarchy_path'] or section['title']}{pages} `{section['name']}`")
	return "\n".join(lines)


def describe_scope(project: str | None, source_document: str | None) -> str:
	if source_document:
		return _("document {0}").format(source_document)
	if project:
		return _("project {0}").format(project)
	return _("any project")


def unknown_type_hint(section_type: str) -> str:
	known = frappe.get_all("Section Type", fields=["type_name", "label", "description"])
	terms = search_terms(section_type)
	scored = []
	for row in known:
		haystack = " ".join(search_terms(f"{row.type_name} {row.label or ''} {row.description or ''}"))
		hits = sum(1 for term in terms if term in haystack)
		if hits:
			scored.append((hits, row.type_name))
	names = [row.type_name for row in known]
	near = [entry[1] for entry in sorted(scored, reverse=True)] or get_close_matches(
		section_type, names, n=5, cutoff=0.4
	)
	if near:
		return _(
			"'{0}' is not a Section Type in this taxonomy — so this is NOT evidence that the "
			"content is missing. Closest existing types: {1}. Retry with one of those, or call "
			"list_section_types for the full taxonomy."
		).format(section_type, ", ".join(near[:5]))
	return _(
		"'{0}' is not a Section Type in this taxonomy — this says nothing about whether the "
		"content exists. Call list_section_types and retry with a real type."
	).format(section_type)


def _search_sections(ctx: Ctx, args: dict) -> str:
	from wikify.api.explore import UNTAGGED, sections_by_type, type_summary

	section_type = args.get("section_type")
	requested_project = args.get("project")
	project = ctx.default_project(requested_project)
	source_document = ctx.default_document(args.get("source_document"))
	query = (args.get("query") or "").strip()
	scope = describe_scope(project, source_document)
	if requested_project and not project:
		scope = _("{0} ('{1}' matches no project, so the search was NOT scoped to it)").format(
			scope, requested_project
		)

	if not section_type:
		summary = type_summary(source_document=source_document, project=project)
		lines = ["Available section types (pass `section_type` to drill in):"]
		lines += [f"- {s['type_name']}: {s['count']}" for s in summary if s["count"]]
		if len(lines) == 1:
			return _("No tagged sections in {0} yet.").format(scope)
		return "\n".join(lines)

	if section_type != UNTAGGED and not frappe.db.exists("Section Type", section_type):
		return unknown_type_hint(section_type)

	groups = sections_by_type(section_type, source_document=source_document, project=project)
	available = sum(len(group["sections"]) for group in groups)
	if not available:
		summary = type_summary(source_document=source_document, project=project)
		populated = ", ".join(f"{s['type_name']}: {s['count']}" for s in summary if s["count"])
		message = _("'{0}' exists in the taxonomy but has no sections in {1}.").format(section_type, scope)
		return f"{message} " + (
			_("Types that do have sections here: {0}.").format(populated)
			if populated
			else _("No section in this scope carries any type yet.")
		)

	if not query:
		header = _("{0} section(s) of type {1} in {2}:").format(available, section_type, scope)
		return f"{header}\n{format_section_groups(groups)}"

	terms = search_terms(query)
	narrowed = [
		{**group, "sections": [row for row in group["sections"] if matches_terms(row, terms)]}
		for group in groups
	]
	narrowed = [group for group in narrowed if group["sections"]]
	matched = sum(len(group["sections"]) for group in narrowed)
	if not matched:
		header = _(
			"Type {0} has {1} section(s) in {2}, but none of their titles or paths contain "
			'"{3}" — the query filter was IGNORED (it is a hint, not proof of absence). '
			"All {1} are listed below:"
		).format(section_type, available, scope, query)
		return f"{header}\n{format_section_groups(groups)}"
	header = _('{0} of {1} section(s) of type {2} in {3} match "{4}":').format(
		matched, available, section_type, scope, query
	)
	return f"{header}\n{format_section_groups(narrowed)}"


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
		name="list_section_types",
		side="server",
		description="List the Section Type taxonomy (the available tags) with labels and descriptions.",
		parameters={"type": "object", "properties": {}},
		handler=_list_section_types,
	),
	Tool(
		name="search_sections",
		side="server",
		# nosemgrep
		description=(
			"Find sections across documents by Section Type (Explore-style). Optionally scope "
			"to a project or the attached document, and narrow with a title/path `query`. "
			"Omit section_type to list the available types with counts. The reply always "
			"states how many sections the type has in scope — read that count before "
			"concluding anything is absent."
		),
		parameters={
			"type": "object",
			"properties": {
				"section_type": {"type": "string", "description": "Section Type to filter by."},
				"query": {
					"type": "string",
					"description": (
						"Optional narrowing hint matched against title/path. It never hides the "
						"type's sections — when it matches none, all of them are returned."
					),
				},
				"project": {"type": "string", "description": "Optional Wikify Project to scope to."},
				"source_document": {"type": "string", "description": "Optional single-document scope."},
			},
		},
		handler=_search_sections,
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

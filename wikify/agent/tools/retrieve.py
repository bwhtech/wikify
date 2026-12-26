from __future__ import annotations

import frappe
from frappe import _

from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import as_document_text, find_document, find_project
from wikify.rag import search as rag_search

EXCERPT_LIMIT = 700


def format_hits(hits: list[dict], mode: str) -> str:
	pages = dict(
		frappe.get_all(
			"Source Section",
			filters={"name": ["in", [hit["section"] for hit in hits]], "wiki_document": ["is", "set"]},
			fields=["name", "wiki_document"],
			as_list=True,
		)
	)
	lines = [f"{len(hits)} result(s) ({mode}):"]
	for position, hit in enumerate(hits, start=1):
		lines.append(
			f"\n[{position}] {rag_search.crumb(hit)} [{rag_search.page_label(hit)}] "
			+ (f"wiki page `{pages[hit['section']]}`" if hit["section"] in pages else "no wiki page")
		)
		text = hit.get("text") or ""
		lines.append(as_document_text(text if len(text) <= EXCERPT_LIMIT else text[:EXCERPT_LIMIT] + "…"))
	return "\n".join(lines)


def semantic_search(tool_args: dict) -> str:
	from wikify.api.rag import search

	query = (tool_args.get("query") or "").strip()
	if not query:
		return _("Provide a `query` to search for.")
	project = tool_args.get("project") and find_project(tool_args.get("project"))
	if tool_args.get("project") and not project:
		return _("Project '{0}' not found. Pass the project id that current_view shows.").format(
			tool_args["project"]
		)
	result = search(
		query,
		project=project and project.name,
		source_document=tool_args.get("source_document") and find_document(tool_args.get("source_document")),
		limit=tool_args.get("limit") or 8,
		mode=tool_args.get("mode") or "hybrid",
	)
	hits = result["hits"]
	if not hits:
		return _("Nothing in the index matches that. Try different wording, or drop the filters.")
	return format_hits(hits, result["mode"])


TOOLS = [
	Tool(
		name="semantic_search",
		# nosemgrep
		description=(
			"Search all documents by meaning and by keyword, returning ranked excerpts with their "
			"wiki page ids. The excerpts are the text as imported from the PDF, without later wiki "
			"edits, so read a hit with read_wiki_page before you quote it. Pass the project or "
			"document the user is in to stay inside it."
		),
		parameters={
			"type": "object",
			"properties": {
				"query": {"type": "string", "description": "What to search for."},
				"mode": {
					"type": "string",
					"enum": ["hybrid", "vector", "fts"],
					"description": "hybrid (default), vector, or fts (keyword).",
				},
				"limit": {"type": "integer", "description": "Max results, default 8."},
				"project": {"type": "string", "description": "Optional Wikify Project scope."},
				"source_document": {"type": "string", "description": "Optional single-document scope."},
			},
			"required": ["query"],
		},
		handler=semantic_search,
	),
]

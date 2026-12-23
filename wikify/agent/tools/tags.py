"""Page tag tools: see which wiki pages have a tag, and set tags on pages. The tags themselves are
the values of a filter, so filters.py creates, renames, merges and deletes them."""

from __future__ import annotations

import frappe
from frappe import _

from wikify import categories
from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import as_texts, find_document, find_filter, find_values, match_value
from wikify.api import categories as categories_api
from wikify.roles import can_manage_wikify


def _page_filter(tool_args: dict) -> frappe._dict:
	found = find_filter(tool_args.get("filter") or categories.page_tag_filter())
	if not found.is_page:
		frappe.throw(
			_("{0} is set on documents, not on pages. Use list_documents or edit_document_values.").format(
				found.name
			)
		)
	return found


def _list_tags(tool_args: dict) -> str:
	filter_name = _page_filter(tool_args).name
	source_document = tool_args.get("source_document") and find_document(tool_args.get("source_document"))
	if tool_args.get("tag"):
		return _pages_with_tag(filter_name, str(tool_args["tag"]), source_document)

	tags = frappe.get_all(
		"Wikify Category",
		filters={"filter": filter_name},
		fields=["name", "label"],
		order_by="label asc",
	)
	counts = categories_api.section_counts()
	lines = [_("{0}: {1} tag(s)").format(filter_name, len(tags))]
	for tag in tags:
		count = counts.get(tag.name, 0)
		lines.append(f"- {tag.label} `{tag.name}` ({count} page{'' if count == 1 else 's'})")
	if source_document:
		labels = {tag.name: tag.label for tag in tags}
		if pages := _document_tag_breakdown(source_document, filter_name, labels):
			lines += ["", pages]
	return "\n".join(lines)


def _pages_with_tag(filter_name: str, token: str, source_document: str | None = None) -> str:
	cat = find_values(filter_name, [token])[0]
	sec_names = frappe.get_all(
		"Wikify Category Link",
		filters={"parenttype": categories.SECTION, "filter": filter_name, "category": cat.name},
		pluck="parent",
	)
	if not sec_names:
		return _("No pages currently have tag '{0}'.").format(cat.label)
	sec_filters: dict = {
		"name": ["in", sec_names],
		"include_in_wiki": 1,
		"wiki_document": ["is", "set"],
	}
	if source_document:
		sec_filters["source_document"] = source_document
	sections = frappe.get_all(
		"Source Section",
		filters=sec_filters,
		fields=["title", "wiki_document", "source_document"],
		order_by="sort_order asc, lft asc",
		limit=100,
	)
	readable_sources = set(
		frappe.get_list(
			categories.IMPORT,
			filters={"source_document": ["in", list({s.source_document for s in sections}) or [""]]},
			pluck="source_document",
			limit=0,
		)
	)
	visible = [s for s in sections if s.source_document in readable_sources]
	if not visible:
		return _("No readable pages currently have tag '{0}'.").format(cat.label)
	lines = [f"Pages with tag '{cat.label}' ({len(visible)}):"]
	for sec in visible:
		lines.append(f"- {sec.title} `{sec.wiki_document}`")
	return "\n".join(lines)


def _document_tag_breakdown(source_document: str, filter_name: str, labels: dict[str, str]) -> str:
	sections = frappe.get_all(
		"Source Section",
		filters={
			"source_document": source_document,
			"include_in_wiki": 1,
			"wiki_document": ["is", "set"],
		},
		fields=["name", "title", "wiki_document", "is_group"],
		order_by="sort_order asc, lft asc",
	)
	content_sections = [s for s in sections if not s.is_group]
	if not content_sections:
		return ""
	vals = categories.get_values([s.name for s in content_sections], categories.SECTION)
	lines = [f"Pages in document `{source_document}`:"]
	for sec in content_sections:
		tag_labels = [labels[c] for c in vals.get(sec.name, {}).get(filter_name, []) if c in labels]
		tag_text = ", ".join(tag_labels) if tag_labels else "(untagged)"
		lines.append(f"- {sec.title} `{sec.wiki_document}`: {tag_text}")
	return "\n".join(lines)


def _resolve_tag_tokens(
	filter_name: str, tokens: list[str], *, create_missing: bool
) -> tuple[list[str], list[str], str | None]:
	"""Resolve tag IDs or labels into `(category_names, labels, error)`."""
	names: list[str] = []
	labels: list[str] = []
	can_manage = can_manage_wikify()
	for token in tokens:
		found = match_value(filter_name, token)
		if found:
			names.append(found.name)
			labels.append(found.label)
			continue
		if create_missing and can_manage:
			new_name, _created = categories.ensure_value(filter_name, token)
			stored = frappe.db.get_value("Wikify Category", new_name, "label") or token
			names.append(new_name)
			labels.append(stored)
		elif create_missing and not can_manage:
			return (
				[],
				[],
				_(
					"Tag '{0}' does not exist, and only a Wikify Admin or Wikify Manager can create new tags."
				).format(token),
			)
		else:
			return [], [], _("Tag '{0}' not found under {1}.").format(token, filter_name)
	return names, labels, None


def _find_existing_tokens(filter_name: str, tokens: list[str]) -> tuple[list[str], list[str]]:
	names: list[str] = []
	labels: list[str] = []
	for token in tokens:
		if found := match_value(filter_name, token):
			names.append(found.name)
			labels.append(found.label)
	return names, labels


def _format_tag_edit_summary(
	has_replace: bool,
	replace_labels: list[str],
	add_labels: list[str],
	remove_labels: list[str],
) -> str:
	if has_replace:
		return _("set to {0}").format(", ".join(f"'{lbl}'" for lbl in replace_labels) or "none (cleared)")
	parts: list[str] = []
	if add_labels:
		parts.append(_("added {0}").format(", ".join(f"'{lbl}'" for lbl in add_labels)))
	if remove_labels:
		parts.append(_("removed {0}").format(", ".join(f"'{lbl}'" for lbl in remove_labels)))
	return "; ".join(parts) or _("no tag changes")


def _edit_page_tags(tool_args: dict) -> str:
	filter_name = _page_filter(tool_args).name
	wiki_docs = as_texts(tool_args.get("wiki_documents"))
	if not wiki_docs:
		return _("Provide one or more wiki page ids in `wiki_documents`.")

	has_replace = "replace" in tool_args and tool_args["replace"] is not None
	raw_add = as_texts(tool_args.get("add"))
	raw_remove = as_texts(tool_args.get("remove"))
	if not has_replace and not raw_add and not raw_remove:
		return _("Provide at least one of `add`, `remove`, or `replace`.")

	create_missing = bool(tool_args.get("create_missing", True))
	add_ids, add_labels, err = _resolve_tag_tokens(filter_name, raw_add, create_missing=create_missing)
	if err:
		return err
	remove_ids, remove_labels = _find_existing_tokens(filter_name, raw_remove)
	replace_ids: list[str] | None = None
	replace_labels: list[str] = []
	if has_replace:
		replace_ids, replace_labels, err = _resolve_tag_tokens(
			filter_name, as_texts(tool_args["replace"]), create_missing=create_missing
		)
		if err:
			return err

	try:
		res = categories_api.bulk_edit_page_tags(
			filter=filter_name,
			wiki_documents=wiki_docs,
			add=add_ids if not has_replace else None,
			remove=remove_ids if not has_replace else None,
			replace=replace_ids,
		)
	except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError) as exc:
		return str(exc)

	action_text = _format_tag_edit_summary(has_replace, replace_labels, add_labels, remove_labels)
	skipped_note = (
		" "
		+ _("Skipped {0}: a group, or a page added by hand and not from the PDF, cannot hold tags.").format(
			res["skipped"]
		)
		if res["skipped"]
		else ""
	)
	return _("Updated tags on {0} of {1} page(s): {2}.{3}").format(
		res["updated"], res["total"], action_text, skipped_note
	)


TOOLS = [
	Tool(
		name="list_tags",
		description=(  # nosemgrep
			"List the page tags with how many wiki pages have each. With `source_document`, also show "
			"the tags of each page in it. Pass `tag` to list the wiki pages that have that tag instead."
		),
		parameters={
			"type": "object",
			"properties": {
				"filter": {"type": "string", "description": "A page filter's name. Default Tags."},
				"tag": {
					"type": "string",
					"description": "Optional tag label or id to list all wiki pages that carry it.",
				},
				"source_document": {
					"type": "string",
					"description": "Optional document id to include per-page tags.",
				},
			},
		},
		handler=_list_tags,
	),
	Tool(
		name="edit_page_tags",
		description=(  # nosemgrep
			"Add, remove, or replace tags on one or many wiki pages at once. Pass tag labels or ids. "
			"Works on both draft and published pages the user can edit."
		),
		parameters={
			"type": "object",
			"properties": {
				"wiki_documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Wiki page ids from read_wiki_tree.",
				},
				"add": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Tag labels or ids to add (preserving existing tags).",
				},
				"remove": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Tag labels or ids to remove.",
				},
				"replace": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Replace all tags on these pages with exactly this list (use [] to clear).",
				},
				"filter": {"type": "string", "description": "A page filter's name. Default Tags."},
				"create_missing": {
					"type": "boolean",
					"description": "Create unknown tags automatically when an admin or manager (default true).",
				},
			},
			"required": ["wiki_documents"],
		},
		handler=_edit_page_tags,
		mutates=True,
	),
]

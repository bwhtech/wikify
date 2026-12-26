"""Page tag tools: see which wiki pages have a tag, and set tags on pages. The tags themselves are
the values of a filter, so filters.py creates, renames, merges and deletes them."""

from __future__ import annotations

import frappe
from frappe import _

from wikify import categories
from wikify.agent import cards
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
	filter_name: str, tokens: list[str], *, create_missing: bool, dry_run: bool = False
) -> tuple[list[str], list[str], str | None]:
	"""Resolve tag IDs or labels into `(category_names, labels, error)`. A dry run leaves out the
	names of tags it would create."""
	resolved: dict[str, tuple[str | None, str]] = {}
	can_manage = can_manage_wikify()

	def add(name: str | None, label: str) -> None:
		resolved.setdefault(categories.normalize(label), (name, label))

	for token in tokens:
		found = match_value(filter_name, token)
		if found:
			add(found.name, found.label)
		elif create_missing and can_manage and dry_run:
			add(None, token)
		elif create_missing and can_manage:
			new_name, _created = categories.ensure_value(filter_name, token)
			add(new_name, frappe.db.get_value("Wikify Category", new_name, "label") or token)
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
	names = [name for name, _label in resolved.values() if name]
	return names, [label for _name, label in resolved.values()], None


def _format_tag_edit_summary(labels: dict[str, list[str]]) -> str:
	if "replace" in labels:
		return _("set to {0}").format(cards.quote_all(labels["replace"]) or _("none (cleared)"))
	parts = {"add": _("added {0}"), "remove": _("removed {0}")}
	return "; ".join(parts[key].format(cards.quote_all(labels[key])) for key in parts if labels.get(key))


def _tag_edits(tool_args: dict, *, dry_run: bool = False) -> tuple[str, dict, dict]:
	"""The filter, and the tag ids and tag labels to add, remove or replace."""
	filter_name = _page_filter(tool_args).name
	if not as_texts(tool_args.get("wiki_documents")):
		frappe.throw(_("Provide one or more wiki page ids in `wiki_documents`."))
	given = {key: as_texts(tool_args.get(key)) for key in ("remove", "add")}
	if tool_args.get("replace") is not None:
		given = {"replace": as_texts(tool_args["replace"])}
	elif not any(given.values()):
		frappe.throw(_("Provide at least one of `add`, `remove`, or `replace`."))
	ids, labels = {}, {}
	for key, tokens in given.items():
		ids[key], labels[key], error = _resolve_tag_tokens(
			filter_name,
			tokens,
			create_missing=key != "remove" and bool(tool_args.get("create_missing", True)),
			dry_run=dry_run,
		)
		if error:
			frappe.throw(error)
	return filter_name, ids, labels


def _tags_card(tool_args: dict) -> str:
	filter_name, _ids, labels = _tag_edits(tool_args, dry_run=True)
	sections = categories.sections_for_wiki_documents(as_texts(tool_args.get("wiki_documents")))
	for section in sections.values():
		categories_api.get_holder(categories.SECTION, section, "write")
	known = dict(
		frappe.get_all(
			"Wikify Category", filters={"filter": filter_name}, fields=["name", "label"], as_list=True
		)
	)
	changes = _tag_changes(filter_name, sections, labels, known)
	if not changes:
		frappe.throw(
			_("Nothing changed: these pages already have these tags, are groups, or are not from the PDF.")
		)
	new = [
		label for key in ("add", "replace") for label in labels.get(key, []) if label not in known.values()
	]
	return "\n\n".join(
		[
			_("Change {0} on {1} wiki page(s):").format(cards.quote(filter_name), len(changes)),
			cards.bullets(changes),
			(_("New in {0}: {1}.").format(filter_name, cards.quote_all(new)) + " " if new else "")
			+ _("Done has no Undo for this."),
		]
	)


def _tag_changes(filter_name: str, sections: dict, labels: dict, known: dict[str, str]) -> list[str]:
	"""A line with the tags before and after, for each page that changes."""
	allow_multiple = bool(find_filter(filter_name).allow_multiple)
	if not allow_multiple and len(labels.get("replace", labels.get("add", []))) > 1:
		frappe.throw(_("{0} takes one value.").format(filter_name))
	held = categories.get_values(list(sections.values()), categories.SECTION)
	titles = dict(
		frappe.get_all(
			"Wiki Document",
			filters={"name": ("in", list(sections) or [""])},
			fields=["name", "title"],
			as_list=True,
		)
	)
	lines = []
	for page, section in sections.items():
		before = [known[tag] for tag in held.get(section, {}).get(filter_name, [])]
		after = categories.next_values(
			before,
			allow_multiple=allow_multiple,
			add_list=labels.get("add", []),
			remove_set=set(labels.get("remove", [])),
			replace_list=labels.get("replace"),
		)
		if after != before:
			shown = [cards.quote_all(tags) or _("no value") for tags in (before, after)]
			lines.append(f"{cards.quote(titles[page])}: {shown[0]} → {shown[1]}")
	return lines


def _log_tag_edit(sections: list[str], message: str) -> None:
	from wikify.jobs._util import log

	changed = frappe.get_all(
		categories.SECTION,
		filters={"name": ("in", sections or [""])},
		fields=["source_document", "title"],
	)
	titles: dict[str, list[str]] = {}
	for row in changed:
		titles.setdefault(row.source_document, []).append(row.title)
	for source_document, pages in titles.items():
		if imp := frappe.db.get_value(categories.IMPORT, {"source_document": source_document}):
			said = _("Tags on {0} page(s), {1}").format(len(pages), message)
			log(imp, "info", "assistant", said, meta={"titles": pages}, event="assistant")


def _edit_page_tags(tool_args: dict) -> str:
	filter_name, edits, labels = _tag_edits(tool_args)
	res = categories_api.bulk_edit_page_tags(
		filter=filter_name, wiki_documents=as_texts(tool_args.get("wiki_documents")), **edits
	)
	action_text = _format_tag_edit_summary(labels)
	_log_tag_edit(list(res["sections"]), f"{filter_name}: {action_text}")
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
		card=_tags_card,
		mutates=True,
	),
]

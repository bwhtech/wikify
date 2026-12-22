"""Tag tools: inspect, create, rename, merge, delete, and bulk-assign page-level tags."""

from __future__ import annotations

import frappe
from frappe import _

from wikify import categories
from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.api import categories as categories_api
from wikify.api.permission import assert_readable
from wikify.roles import can_manage_wikify


def _resolve_filter(explicit: str | None) -> tuple[str | None, str | None]:
	if explicit:
		if not frappe.db.exists("Wikify Filter", explicit):
			return None, _("Filter '{0}' not found.").format(explicit)
		return explicit, None
	default_filter = categories.page_tag_filter()
	if not default_filter:
		return None, _("No page-level Tags filter exists on this site.")
	return default_filter, None


def _find_category(filter_name: str, token: str) -> frappe._dict | None:
	token = (token or "").strip()
	if not token:
		return None
	by_name = frappe.db.get_value(
		"Wikify Category",
		{"name": token, "filter": filter_name},
		["name", "label", "filter"],
		as_dict=True,
	)
	if by_name:
		return by_name
	matched_name = categories.find_value(filter_name, token)
	if not matched_name:
		return None
	return frappe.db.get_value("Wikify Category", matched_name, ["name", "label", "filter"], as_dict=True)


def _list_tags(ctx: Ctx, args: dict) -> str:
	filter_name, error = _resolve_filter(args.get("filter"))
	if error:
		return error
	filter_doc = frappe.db.get_value(
		"Wikify Filter", filter_name, ["label", "level", "allow_multiple"], as_dict=True
	)
	values = frappe.get_all(
		"Wikify Category",
		filters={"filter": filter_name},
		fields=["name", "label"],
		order_by="label asc",
	)
	is_page = (filter_doc.level or categories.DOCUMENT_LEVEL) == categories.PAGE_LEVEL
	counts = categories_api.section_counts() if is_page else categories_api.document_counts()

	scope = "page-level" if is_page else "document-level"
	cardinality = "multiple allowed" if filter_doc.allow_multiple else "single value"
	header = f"Filter '{filter_doc.label}' ({scope}, {cardinality}): {len(values)} tag(s)"
	lines = [header]
	if values:
		for val in values:
			cnt = counts.get(val.name, 0)
			unit = "page" if is_page else "document"
			lines.append(f"- {val.label} `{val.name}` ({cnt} {unit}{'' if cnt == 1 else 's'})")
	else:
		lines.append("(no tags yet)")

	source_document = ctx.default_document(args.get("source_document"))
	assert_readable(None, source_document)
	if is_page and args.get("tag"):
		tag_pages = _pages_with_tag(filter_name, str(args.get("tag")), source_document)
		if tag_pages:
			lines.append("")
			lines.append(tag_pages)
	elif is_page and source_document:
		doc_section = _document_tag_breakdown(source_document, filter_name, {v.name: v.label for v in values})
		if doc_section:
			lines.append("")
			lines.append(doc_section)

	return "\n".join(lines)


def _pages_with_tag(filter_name: str, token: str, source_document: str | None = None) -> str:
	cat = _find_category(filter_name, token)
	if not cat:
		return _("Tag '{0}' not found under {1}.").format(token, filter_name)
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


def _create_tag(ctx: Ctx, args: dict) -> str:
	if not can_manage_wikify():
		return _("Only a Wikify Admin or Wikify Manager can create new tags.")
	filter_name, error = _resolve_filter(args.get("filter"))
	if error:
		return error
	label = " ".join((args.get("label") or "").split())
	if not label:
		return _("Provide a non-empty `label`.")
	name, created = categories.ensure_value(filter_name, label)
	stored = frappe.db.get_value("Wikify Category", name, "label") or label
	if created:
		return _("Created tag '{0}' `{1}` under {2}.").format(stored, name, filter_name)
	return _("Tag '{0}' `{1}` already exists under {2}.").format(stored, name, filter_name)


def _rename_tag(ctx: Ctx, args: dict) -> str:
	if not can_manage_wikify():
		return _("Only a Wikify Admin or Wikify Manager can rename tags.")
	filter_name, error = _resolve_filter(args.get("filter"))
	if error:
		return error
	cat = _find_category(filter_name, args.get("tag") or "")
	if not cat:
		return _("Tag '{0}' not found under {1}. Use list_tags to check existing tags.").format(
			args.get("tag"), filter_name
		)
	new_label = " ".join((args.get("new_label") or "").split())
	if not new_label:
		return _("Provide a non-empty `new_label`.")
	if cat.label == new_label:
		return _("Tag '{0}' already has that label.").format(cat.label)
	try:
		result = categories.rename_value(cat.name, new_label)
	except frappe.DuplicateEntryError:
		return _(
			"A tag named '{0}' already exists under {1}. Use merge_tags to merge '{2}' into '{0}'."
		).format(new_label, filter_name, cat.label)
	except frappe.ValidationError as exc:
		return str(exc)
	return _("Renamed tag '{0}' to '{1}' `{2}`.").format(result["old_label"], result["label"], result["name"])


def _resolve_merge_sources(
	filter_name: str, raw_sources: list[str], target_name: str
) -> tuple[list[str], list[str]]:
	source_names: list[str] = []
	missing: list[str] = []
	for token in raw_sources:
		found = _find_category(filter_name, str(token))
		if not found:
			missing.append(str(token))
		elif found.name != target_name:
			source_names.append(found.name)
	return source_names, missing


def _ensure_merge_target(filter_name: str, into_token: str) -> tuple[frappe._dict, bool]:
	target = _find_category(filter_name, into_token)
	if target:
		return target, False
	target_name, created = categories.ensure_value(filter_name, into_token)
	row = frappe.db.get_value("Wikify Category", target_name, ["name", "label", "filter"], as_dict=True)
	return row, created


def _merge_tags(ctx: Ctx, args: dict) -> str:
	if not can_manage_wikify():
		return _("Only a Wikify Admin or Wikify Manager can merge tags.")
	filter_name, error = _resolve_filter(args.get("filter"))
	if error:
		return error
	raw_sources = args.get("sources") or []
	if isinstance(raw_sources, str):
		raw_sources = [raw_sources]
	into_token = " ".join((args.get("into") or "").split())
	if not raw_sources:
		return _("Provide at least one source tag in `sources`.")
	if not into_token:
		return _("Provide the target tag name or id in `into`.")

	target, created_target = _ensure_merge_target(filter_name, into_token)
	source_names, missing = _resolve_merge_sources(filter_name, raw_sources, target.name)
	if missing:
		return _("Could not find tag(s) under {0}: {1}. Use list_tags first.").format(
			filter_name, ", ".join(missing)
		)
	if not source_names:
		return _("Nothing to merge: every source tag is already '{0}'.").format(target.label)

	try:
		result = categories.merge_values(source_names, target.name)
	except frappe.ValidationError as exc:
		return str(exc)

	merged = ", ".join(f"'{label}'" for label in result["merged_labels"])
	note = " " + _("(created new target tag)") if created_target else ""
	return _("Merged {0} into '{1}'{2}. Moved {3} link(s).").format(
		merged, result["target_label"], note, result["moved_links"]
	)


def _delete_tag(ctx: Ctx, args: dict) -> str:
	if not can_manage_wikify():
		return _("Only a Wikify Admin or Wikify Manager can delete tags.")
	filter_name, error = _resolve_filter(args.get("filter"))
	if error:
		return error
	cat = _find_category(filter_name, args.get("tag") or "")
	if not cat:
		return _("Tag '{0}' not found under {1}.").format(args.get("tag"), filter_name)
	result = categories.remove_value(cat.name)
	return _("Deleted tag '{0}' and removed it from {1} item(s).").format(
		result["label"], result["removed_links"]
	)


def _resolve_tag_tokens(
	filter_name: str, tokens: list[str], *, create_missing: bool
) -> tuple[list[str], list[str], str | None]:
	"""Resolve tag IDs or labels into `(category_names, labels, error)`."""
	names: list[str] = []
	labels: list[str] = []
	can_manage = can_manage_wikify()
	for raw in tokens:
		token = " ".join(str(raw or "").split())
		if not token:
			continue
		found = _find_category(filter_name, token)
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
		if found := _find_category(filter_name, str(token)):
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


def _edit_page_tags(ctx: Ctx, args: dict) -> str:
	filter_name, error = _resolve_filter(args.get("filter"))
	if error:
		return error
	wiki_docs = args.get("wiki_documents") or []
	if isinstance(wiki_docs, str):
		wiki_docs = [wiki_docs]
	if not wiki_docs:
		return _("Provide one or more wiki page ids in `wiki_documents`.")

	has_replace = "replace" in args and args["replace"] is not None
	raw_add = args.get("add") or []
	raw_remove = args.get("remove") or []
	if not has_replace and not raw_add and not raw_remove:
		return _("Provide at least one of `add`, `remove`, or `replace`.")

	create_missing = bool(args.get("create_missing", True))
	add_ids, add_labels, err = _resolve_tag_tokens(filter_name, raw_add, create_missing=create_missing)
	if err:
		return err
	remove_ids, remove_labels = _find_existing_tokens(filter_name, raw_remove)
	replace_ids: list[str] | None = None
	replace_labels: list[str] = []
	if has_replace:
		replace_ids, replace_labels, err = _resolve_tag_tokens(
			filter_name, args.get("replace") or [], create_missing=create_missing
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


def _summarize_merge(tool_args: dict) -> str:
	sources = tool_args.get("sources") or []
	if isinstance(sources, str):
		sources = [sources]
	joined = ", ".join(f"'{_label(s)}'" for s in sources)
	return _("Merge {0} into '{1}' across all pages. The merged source tags will be removed.").format(
		joined or "selected tags", _label(tool_args.get("into"))
	)


def _summarize_delete(tool_args: dict) -> str:
	return _("Remove tag '{0}' from all pages and delete it. This cannot be undone.").format(
		_label(tool_args.get("tag"))
	)


def _label(tag: str | None) -> str:
	"""The model may name a tag by its id, which means nothing to the user."""
	return (tag and frappe.db.get_value("Wikify Category", tag, "label")) or tag or ""


TOOLS = [
	Tool(
		name="list_tags",
		side="server",
		description=(  # nosemgrep
			"List all tags (and page counts) under the page-level Tags filter, or another named "
			"filter. With `source_document`, also shows each wiki page's current tags. "
			"Pass `tag` to list all readable wiki pages carrying that tag."
		),
		parameters={
			"type": "object",
			"properties": {
				"filter": {"type": "string", "description": "Optional filter name; defaults to Tags."},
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
		name="create_tag",
		side="server",
		description="Create a new tag under the Tags filter (or another filter). Admin or Manager only.",
		parameters={
			"type": "object",
			"properties": {
				"label": {"type": "string", "description": "Tag name to create."},
				"filter": {"type": "string", "description": "Optional filter name; defaults to Tags."},
			},
			"required": ["label"],
		},
		handler=_create_tag,
		mutates=True,
	),
	Tool(
		name="rename_tag",
		side="server",
		description=(  # nosemgrep
			"Rename an existing tag site-wide, updating every page that uses it. "
			"Pass either the tag's current label or id. Admin or Manager only."
		),
		parameters={
			"type": "object",
			"properties": {
				"tag": {"type": "string", "description": "Current tag label or category id."},
				"new_label": {"type": "string", "description": "New label for the tag."},
				"filter": {"type": "string", "description": "Optional filter name; defaults to Tags."},
			},
			"required": ["tag", "new_label"],
		},
		handler=_rename_tag,
		mutates=True,
	),
	Tool(
		name="merge_tags",
		side="server",
		description=(  # nosemgrep
			"Merge one or more source tags into a target tag across all pages, then delete the "
			"source tags. If the target tag does not exist yet, it is created automatically. "
			"Admin or Manager only; requires user confirmation."
		),
		parameters={
			"type": "object",
			"properties": {
				"sources": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Tag labels or ids to merge away.",
				},
				"into": {"type": "string", "description": "Target tag label or id to keep."},
				"filter": {"type": "string", "description": "Optional filter name; defaults to Tags."},
			},
			"required": ["sources", "into"],
		},
		handler=_merge_tags,
		confirm=True,
		confirm_summary=_summarize_merge,
		mutates=True,
	),
	Tool(
		name="delete_tag",
		side="server",
		description=(  # nosemgrep
			"Remove a tag from every page and delete it. Pages stay intact. "
			"Admin or Manager only; requires user confirmation."
		),
		parameters={
			"type": "object",
			"properties": {
				"tag": {"type": "string", "description": "Tag label or category id to delete."},
				"filter": {"type": "string", "description": "Optional filter name; defaults to Tags."},
			},
			"required": ["tag"],
		},
		handler=_delete_tag,
		confirm=True,
		confirm_summary=_summarize_delete,
		mutates=True,
	),
	Tool(
		name="edit_page_tags",
		side="server",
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
				"filter": {"type": "string", "description": "Optional filter name; defaults to Tags."},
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

"""Wiki tools: read and change the draft wiki of a document in review. The draft wiki is
the content; Source Pages and Source Sections are read-only evidence once it exists.

Content writes record a `Wikify Review Decision` with the page before and after, so the
user can undo them from the review's Done list, the same as a fix applied by button."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils.nestedset import get_descendants_of

from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.engine import store

BODY_LIMIT = 6000


class Refused(Exception):
	pass


def apply_edit(old: str, args: dict) -> tuple[str | None, str | None]:
	"""The find and replace contract: (new_body, None) or (None, error)."""
	mode = args.get("mode") or ("find_replace" if args.get("find") is not None else "replace")

	if mode == "find_replace":
		find, replace = args.get("find") or "", args.get("replace")
		if not find:
			return None, _("Provide the exact `find` text (and `replace`) for find_replace mode.")
		if replace is None:
			return None, _("Provide `replace` (may be empty to delete the matched text).")
		count = old.count(find)
		if count != 1:
			return None, _(
				"find_replace needs exactly ONE occurrence; found {0}. Nothing was changed. "
				"Include more surrounding context in `find` to make it unique."
			).format(count)
		return old.replace(find, replace, 1), None
	if mode == "replace":
		content = args.get("content")
		if content is None:
			return None, _("Provide `content` (the full new markdown body) for replace mode.")
		return content, None
	return None, _("`mode` must be 'replace' or 'find_replace'.")


def import_of_page(wiki_document: str):
	"""The import whose draft wiki holds the page. Refuses unless it can be edited."""
	from wiki.api.wiki_space import _get_wiki_space_for_document

	if not frappe.db.exists("Wiki Document", wiki_document):
		raise Refused(_("Wiki page {0} not found. Use the ids from read_wiki_tree.").format(wiki_document))
	space = _get_wiki_space_for_document(wiki_document)
	name = space and frappe.db.get_value("Wikify Import", {"wiki_space": space})
	if not name:
		raise Refused(_("Page {0} is not in a Wikify draft wiki.").format(wiki_document))
	imp = frappe.get_doc("Wikify Import", name)
	if not frappe.has_permission("Wikify Import", "write", doc=imp):
		raise Refused(_("You cannot change this wiki."))
	if imp.status != "In Review":
		raise Refused(_("This wiki is {0}. Only a draft in review can be changed here.").format(imp.status))
	return imp


def section_of(source_document: str, wiki_document: str):
	return next(
		(s for s in store.get_review_sections(source_document) if s.wiki_document == wiki_document), None
	)


def wiki_space_of(source_document: str) -> str | None:
	return frappe.db.get_value("Wikify Import", {"source_document": source_document}, "wiki_space")


def page_range(section) -> str:
	if not section or not section.page_start:
		return ""
	end = section.page_end
	return (
		f"p.{section.page_start}" if not end or end == section.page_start else f"p.{section.page_start}-{end}"
	)


def render_wiki_tree(source_document: str) -> str:
	space = wiki_space_of(source_document)
	root = space and frappe.db.get_value("Wiki Space", space, "root_group")
	if not root:
		return _("Document {0} has no draft wiki yet.").format(source_document)
	docs = frappe.get_all(
		"Wiki Document",
		filters={"name": ["in", get_descendants_of("Wiki Document", root, ignore_permissions=True) or [""]]},
		fields=["name", "title", "parent_wiki_document", "is_group", "sort_order"],
		order_by="sort_order asc, lft asc",
	)
	sections = {s.wiki_document: s for s in store.get_review_sections(source_document) if s.wiki_document}
	children: dict[str, list] = {}
	for doc in docs:
		children.setdefault(doc.parent_wiki_document, []).append(doc)
	lines: list[str] = []

	def walk(parent: str, depth: int) -> None:
		for doc in children.get(parent, []):
			section = sections.get(doc.name)
			pages = f" [{page_range(section)}]" if page_range(section) else ""
			kind = " (group)" if doc.is_group else ""
			stype = f" type {section.section_type}" if section and section.section_type else ""
			lines.append(f"{'  ' * depth}- {doc.title}{kind}{stype}{pages} `{doc.name}`")
			walk(doc.name, depth + 1)

	walk(root, 1)
	return "\n".join(lines) or _("The draft wiki is empty.")


def _read_wiki_tree(ctx: Ctx, args: dict) -> str:
	source_document = ctx.default_document(args.get("source_document"))
	if not source_document:
		return _("No document specified. Open a document or pass `source_document`.")
	return f"Draft wiki of {source_document}:\n{render_wiki_tree(source_document)}"


def _read_wiki_page(ctx: Ctx, args: dict) -> str:
	return describe_wiki_page(args.get("wiki_document"))


def describe_wiki_page(name: str | None) -> str:
	from wikify.engine.lint import lint_markdown

	doc = name and frappe.db.get_value(
		"Wiki Document", name, ["title", "route", "content", "is_group"], as_dict=True
	)
	if not doc:
		return _("Wiki page {0} not found. Use the ids from read_wiki_tree.").format(name)
	source_document = document_of_page(name)
	section = source_document and section_of(source_document, name)
	meta = [f"Wiki page '{doc.title}' `{name}` at /{doc.route}"]
	if section:
		meta.append(f"PDF pages: {page_range(section) or 'none'}. Type: {section.section_type or 'none'}.")
	if lint := lint_markdown(doc.content or ""):
		meta.append("Broken markup: " + "; ".join(f"line {i['line']}: {i['message']}" for i in lint))
	body = doc.content or "(empty)"
	return (
		"\n".join(meta)
		+ "\n\n"
		+ (body if len(body) <= BODY_LIMIT else body[:BODY_LIMIT] + "\n… (truncated)")
	)


def space_of_page(wiki_document: str) -> str | None:
	from wiki.api.wiki_space import _get_wiki_space_for_document

	return _get_wiki_space_for_document(wiki_document)


def document_of_page(wiki_document: str) -> str | None:
	space = space_of_page(wiki_document)
	return space and frappe.db.get_value("Wikify Import", {"wiki_space": space}, "source_document")


def write_page(imp, wiki_document: str, content: str, what: str, instruction: str | None = None) -> str:
	"""Write the page and record it as an undoable change. Returns the result text."""
	before = frappe.db.get_value("Wiki Document", wiki_document, "content") or ""
	if content == before:
		return _("Nothing changed: the page already reads like that.")
	after = store.set_wiki_content(wiki_document, content)
	title = frappe.db.get_value("Wiki Document", wiki_document, "title")
	record(imp, f"{what} on '{title}'", wiki_document, before, after, instruction)
	return _("{0} on '{1}' ({2} to {3} chars). The user can undo it from the review's Done list.").format(
		what, title, len(before), len(after)
	)


def record(
	imp,
	summary: str,
	wiki_document: str | None = None,
	before: str | None = None,
	after: str | None = None,
	instruction: str | None = None,
) -> None:
	"""Show the change in the review's Done list and in Logs. Only a content change keeps
	the text before and after, so only that one can be undone."""
	from wikify.jobs._util import log

	store.add_review_decision(
		imp.source_document,
		{
			"id": f"chat:{frappe.generate_hash(length=10)}",
			"code": "chat",
			"title": f"Assistant: {summary}",
			"target": {"doctype": "Wiki Document", "name": wiki_document},
			"fingerprint": "",
		},
		"applied",
		outcome=summary,
		instruction=instruction,
		wiki_document=wiki_document,
		content_before=before,
		content_after=after,
	)
	log(imp.name, "info", "assistant", summary, meta={"wiki_document": wiki_document}, event="assistant")


def _edit_wiki_page(ctx: Ctx, args: dict) -> str:
	name = args.get("wiki_document")
	try:
		imp = import_of_page(name)
	except Refused as error:
		return str(error)
	old = frappe.db.get_value("Wiki Document", name, "content") or ""
	new, error = apply_edit(old, args)
	if error:
		return error
	return write_page(imp, name, new, "Edited the page")


def _add_page_image(ctx: Ctx, args: dict) -> str:
	name = args.get("wiki_document")
	try:
		imp = import_of_page(name)
		page_no = int(args.get("page_no"))
	except Refused as error:
		return str(error)
	except (TypeError, ValueError):
		return _("Provide the PDF `page_no`.")
	image = frappe.db.get_value(
		"Source Page", {"source_document": imp.source_document, "page_no": page_no}, "image"
	)
	if not image:
		return _("Page {0} has no image.").format(page_no)
	content = frappe.db.get_value("Wiki Document", name, "content") or ""
	if image in content:
		return _("The page already shows the image of PDF page {0}.").format(page_no)
	return write_page(
		imp,
		name,
		f"{content.rstrip()}\n\n![Page {page_no}]({image})\n".lstrip(),
		f"Added PDF page {page_no} as an image",
	)


def _rewrite_wiki_page_from_pdf(ctx: Ctx, args: dict) -> str:
	from wikify.engine.reparse import reparse_page
	from wikify.engine.review.suggestions import can_rebuild, section_content
	from wikify.jobs._util import project_context

	name = args.get("wiki_document")
	instruction = (args.get("instruction") or "").strip()
	try:
		imp = import_of_page(name)
	except Refused as error:
		return str(error)
	section = section_of(imp.source_document, name)
	if not section or not can_rebuild(section):
		return _(
			"This page cannot be rebuilt from the PDF: it is a group, has no PDF pages, or shares a "
			"PDF page with another page. Edit it with edit_wiki_page instead."
		)
	pdf_path = store.get_import_pdf_path(imp.source_document)
	if not pdf_path:
		return _("The source PDF of this document is missing.")
	overrides = {}
	try:
		for page_no in range(section.page_start, section.page_end + 1):
			result = reparse_page(
				imp.source_document,
				pdf_path,
				page_no,
				method="vlm",
				instruction=instruction,
				project_context=project_context(imp),
				adopt=False,
			)
			overrides[page_no] = result["markdown"]
	except (ValueError, RuntimeError) as error:
		return _("Re-reading the PDF failed: {0}").format(str(error))
	return write_page(
		imp, name, section_content(section, overrides), "Rewrote the page from the PDF", instruction or None
	)


def _rename_wiki_page(ctx: Ctx, args: dict) -> str:
	name, title = args.get("wiki_document"), (args.get("title") or "").strip()
	if not title:
		return _("Provide a non-empty `title`.")
	try:
		imp = import_of_page(name)
	except Refused as error:
		return str(error)
	doc = frappe.get_doc("Wiki Document", name)
	old, doc.title = doc.title, title
	doc.save(ignore_permissions=True)
	record(imp, f"Renamed '{old}' to '{title}'", name)
	return _("Renamed '{0}' to '{1}'.").format(old, title)


def _move_wiki_page(ctx: Ctx, args: dict) -> str:
	from wiki.api.wiki_space import reorder_wiki_documents

	name, parent = args.get("wiki_document"), args.get("new_parent")
	try:
		imp = import_of_page(name)
		if import_of_page(parent).name != imp.name:
			raise Refused(_("The new parent must be in the same wiki."))
	except Refused as error:
		return str(error)
	if not frappe.db.get_value("Wiki Document", parent, "is_group"):
		return _("The new parent must be a group page.")
	if parent == name or parent in get_descendants_of("Wiki Document", name, ignore_permissions=True):
		return _("A page cannot move under itself.")
	siblings = frappe.get_all(
		"Wiki Document",
		filters={"parent_wiki_document": parent, "name": ["!=", name]},
		order_by="sort_order asc, lft asc",
		pluck="name",
	)
	index = args.get("index")
	index = len(siblings) if index is None else max(0, min(int(index), len(siblings)))
	siblings.insert(index, name)
	reorder_wiki_documents(name, parent, index, json.dumps(siblings))
	title, parent_title = (frappe.db.get_value("Wiki Document", n, "title") for n in (name, parent))
	record(imp, f"Moved '{title}' under '{parent_title}'", name)
	return _("Moved '{0}' under '{1}' at position {2}.").format(title, parent_title, index + 1)


def _create_wiki_page(ctx: Ctx, args: dict) -> str:
	parent, title = args.get("parent"), (args.get("title") or "").strip()
	if not title:
		return _("Provide a non-empty `title`.")
	try:
		imp = import_of_page(parent)
	except Refused as error:
		return str(error)
	if not frappe.db.get_value("Wiki Document", parent, "is_group"):
		return _("The parent must be a group page.")
	doc = frappe.get_doc(
		{
			"doctype": "Wiki Document",
			"title": title,
			"parent_wiki_document": parent,
			"is_group": 1 if args.get("is_group") else 0,
			"is_published": 0,
			"content": args.get("content") or ("" if args.get("is_group") else f"# {title}\n"),
		}
	).insert(ignore_permissions=True)
	record(imp, f"Created the page '{title}'", doc.name)
	return _("Created '{0}' `{1}`.").format(title, doc.name)


def _delete_wiki_page(ctx: Ctx, args: dict) -> str:
	name = args.get("wiki_document")
	try:
		imp = import_of_page(name)
	except Refused as error:
		return str(error)
	if frappe.db.exists("Wiki Document", {"parent_wiki_document": name}):
		return _("This group still holds pages. Move or delete them first.")
	title = frappe.db.get_value("Wiki Document", name, "title")
	frappe.db.set_value("Source Section", {"wiki_document": name}, "wiki_document", None)
	frappe.db.set_value("Wikify Review Decision", {"wiki_document": name}, "wiki_document", None)
	frappe.db.set_value(
		"Wikify Review Decision",
		{"target_doctype": "Wiki Document", "target_name": name},
		"target_name",
		None,
	)
	frappe.delete_doc("Wiki Document", name, ignore_permissions=True)
	record(imp, f"Deleted the page '{title}'")
	return _("Deleted '{0}'.").format(title)


def _set_section_type(ctx: Ctx, args: dict) -> str:
	name, section_type = args.get("wiki_document"), args.get("section_type")
	try:
		imp = import_of_page(name)
	except Refused as error:
		return str(error)
	if section_type and not frappe.db.exists("Section Type", section_type):
		return _("Unknown section type {0}. Use list_section_types.").format(section_type)
	section = section_of(imp.source_document, name)
	if not section:
		return _("This page was not built from a PDF section, so it has no type.")
	store.set_section_type(section.name, section_type or None)
	record(imp, f"Set the type of '{section.title}' to {section_type or 'none'}", name)
	return _("Tagged '{0}' as {1}.").format(section.title, section_type or "(untagged)")


def _wiki_page(description: str = "The wiki page id from read_wiki_tree.") -> dict:
	return {"type": "string", "description": description}


TOOLS = [
	Tool(
		name="read_wiki_tree",
		side="server",
		description=(  # nosemgrep
			"Read a document's draft wiki: every page and group with its id, PDF page range and "
			"section type. Defaults to the attached document."
		),
		parameters={
			"type": "object",
			"properties": {
				"source_document": {"type": "string", "description": "Omit to use the attached document."}
			},
		},
		handler=_read_wiki_tree,
	),
	Tool(
		name="read_wiki_page",
		side="server",
		description="Read one draft wiki page: its markdown, PDF pages, type and any broken markup.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page()},
			"required": ["wiki_document"],
		},
		handler=_read_wiki_page,
	),
	Tool(
		name="edit_wiki_page",
		side="server",
		description=(  # nosemgrep
			"Change a draft wiki page. `find_replace` mode (default when `find` is given) replaces "
			"one exact, unique piece of text; `replace` mode sets the whole page from `content`."
		),
		parameters={
			"type": "object",
			"properties": {
				"wiki_document": _wiki_page(),
				"mode": {"type": "string", "enum": ["find_replace", "replace"]},
				"find": {"type": "string"},
				"replace": {"type": "string"},
				"content": {"type": "string"},
			},
			"required": ["wiki_document"],
		},
		handler=_edit_wiki_page,
		mutates=True,
	),
	Tool(
		name="add_page_image",
		side="server",
		description="Add the picture of one PDF page to the end of a wiki page, so nothing on that PDF page is lost.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page(), "page_no": {"type": "integer"}},
			"required": ["wiki_document", "page_no"],
		},
		handler=_add_page_image,
		mutates=True,
	),
	Tool(
		name="rewrite_wiki_page_from_pdf",
		side="server",
		description=(  # nosemgrep
			"Re-read the PDF pages behind a wiki page with the vision model and replace the page "
			"with the result. Earlier edits to the page are lost. Slow and costs money."
		),
		parameters={
			"type": "object",
			"properties": {
				"wiki_document": _wiki_page(),
				"instruction": {"type": "string", "description": "What the model should do differently."},
			},
			"required": ["wiki_document"],
		},
		handler=_rewrite_wiki_page_from_pdf,
		confirm=True,
		confirm_summary=lambda args: "Re-read this page's PDF pages with the vision model and replace the wiki page.",
		mutates=True,
	),
	Tool(
		name="rename_wiki_page",
		side="server",
		description="Rename a draft wiki page or group.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page(), "title": {"type": "string"}},
			"required": ["wiki_document", "title"],
		},
		handler=_rename_wiki_page,
		mutates=True,
	),
	Tool(
		name="move_wiki_page",
		side="server",
		description="Move a draft wiki page under another group, at `index` among its pages (omit for last).",
		parameters={
			"type": "object",
			"properties": {
				"wiki_document": _wiki_page(),
				"new_parent": _wiki_page("The id of the group to move into."),
				"index": {"type": "integer"},
			},
			"required": ["wiki_document", "new_parent"],
		},
		handler=_move_wiki_page,
		mutates=True,
	),
	Tool(
		name="create_wiki_page",
		side="server",
		description="Add a page or group to the draft wiki, as the last child of `parent`.",
		parameters={
			"type": "object",
			"properties": {
				"parent": _wiki_page("The id of the group to add it to."),
				"title": {"type": "string"},
				"content": {"type": "string"},
				"is_group": {"type": "boolean"},
			},
			"required": ["parent", "title"],
		},
		handler=_create_wiki_page,
		mutates=True,
	),
	Tool(
		name="delete_wiki_page",
		side="server",
		description="Delete a draft wiki page, or an empty group.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page()},
			"required": ["wiki_document"],
		},
		handler=_delete_wiki_page,
		confirm=True,
		confirm_summary=lambda args: "Delete this wiki page. This cannot be undone.",
		mutates=True,
	),
	Tool(
		name="set_section_type",
		side="server",
		description="Set the section type of a wiki page. Use list_section_types for the options; empty clears it.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page(), "section_type": {"type": "string"}},
			"required": ["wiki_document"],
		},
		handler=_set_section_type,
		mutates=True,
	),
]

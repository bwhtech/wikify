"""Wiki tools: read and change the draft wiki of a document in review. The draft wiki is
the content; Source Pages and Source Sections are read-only evidence once it exists.

Content writes record a `Wikify Review Decision` with the page before and after, so the
user can undo them from the review's Done list, the same as a fix applied by button."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.nestedset import get_descendants_of

from wikify import categories
from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.api import wiki as wiki_api
from wikify.api.permission import (
	assert_readable,
	can_edit_wiki_space,
	can_read_wiki_page,
	can_read_wiki_space,
)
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


def import_of_page(wiki_document: str, or_top_level: bool = False):
	"""The import whose draft wiki holds the page. Refuses unless it can be edited. The top level
	holds the pages, so it is a place to put one but never a page to change."""
	from wiki.api.wiki_space import _get_wiki_space_for_document

	if not frappe.db.exists("Wiki Document", wiki_document):
		raise Refused(_("Wiki page {0} not found. Use the ids from read_wiki_tree.").format(wiki_document))
	space = _get_wiki_space_for_document(wiki_document)
	name = space and frappe.db.get_value("Wikify Import", {"wiki_space": space})
	if not name:
		raise Refused(_("Page {0} is not in a Wikify draft wiki.").format(wiki_document))
	if not or_top_level and wiki_api.is_top_level(wiki_document):
		raise Refused(_("This id is the wiki's top level, not a page. Pick a page in it."))
	imp = frappe.get_doc("Wikify Import", name)
	if not (frappe.has_permission("Wikify Import", "write", doc=imp) and can_edit_wiki_space(space)):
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
	if not can_read_wiki_space(space):
		return _("You are not allowed to read this wiki.")
	docs = frappe.get_all(
		"Wiki Document",
		filters={"name": ["in", get_descendants_of("Wiki Document", root, ignore_permissions=True) or [""]]},
		fields=["name", "title", "parent_wiki_document", "is_group", "sort_order"],
		order_by="sort_order asc, lft asc",
	)
	sections = {s.wiki_document: s for s in store.get_review_sections(source_document) if s.wiki_document}
	tag_labels_by_doc = _tag_labels_for_wiki_docs([doc.name for doc in docs if not doc.is_group])
	children: dict[str, list] = {}
	for doc in docs:
		children.setdefault(doc.parent_wiki_document, []).append(doc)
	lines: list[str] = []

	def walk(parent: str, depth: int) -> None:
		for doc in children.get(parent, []):
			section = sections.get(doc.name)
			pages = f" [{page_range(section)}]" if page_range(section) else ""
			kind = " (group)" if doc.is_group else ""
			doc_tags = tag_labels_by_doc.get(doc.name)
			tags_text = f" (tags: {', '.join(doc_tags)})" if doc_tags else ""
			lines.append(f"{'  ' * depth}- {doc.title}{kind}{pages}{tags_text} `{doc.name}`")
			walk(doc.name, depth + 1)

	walk(root, 1)
	top = _("Top level `{0}`: the parent of a page that is in no group.").format(root)
	return "\n".join([top, *(lines or [_("The draft wiki is empty.")])])


def _tag_labels_for_wiki_docs(wiki_documents: list[str]) -> dict[str, list[str]]:
	"""Map wiki_document -> sorted tag labels across all page-level filters."""
	sec_map = categories.sections_for_wiki_documents(wiki_documents)
	if not sec_map:
		return {}
	page_filters = frappe.get_all(
		"Wikify Filter",
		filters={"level": categories.PAGE_LEVEL},
		pluck="name",
		order_by="sort_order asc, label asc",
	)
	if not page_filters:
		return {}
	vals = categories.get_values(list(set(sec_map.values())), categories.SECTION)
	labels = dict(
		frappe.get_all(
			"Wikify Category",
			filters={"filter": ["in", page_filters]},
			fields=["name", "label"],
			as_list=True,
		)
	)
	out: dict[str, list[str]] = {}
	for doc_name, sec_name in sec_map.items():
		sec_vals = vals.get(sec_name, {})
		doc_labels = [
			labels[cat_name]
			for filter_name in page_filters
			for cat_name in sec_vals.get(filter_name, [])
			if cat_name in labels
		]
		if doc_labels:
			out[doc_name] = doc_labels
	return out


def _read_wiki_tree(ctx: Ctx, args: dict) -> str:
	source_document = ctx.default_document(args.get("source_document"))
	if not source_document:
		return _("No document specified. Open a document or pass `source_document`.")
	assert_readable(None, source_document)
	return f"Draft wiki of {source_document}:\n{render_wiki_tree(source_document)}"


def _read_wiki_page(ctx: Ctx, args: dict) -> str:
	name = args.get("wiki_document")
	if name and frappe.db.exists("Wiki Document", name) and not can_read_wiki_page(name):
		return _("You are not allowed to read wiki page {0}.").format(name)
	return describe_wiki_page(name)


def broken_markup(content: str) -> str:
	"""Lint issues with each broken line quoted, so the model can copy it into `find`."""
	from wikify.engine.lint import lint_markdown

	lines = content.split("\n")
	return "; ".join(
		f"line {i['line']} `{lines[i['line'] - 1]}`: {i['message']}" if i["line"] else i["message"]
		for i in lint_markdown(content)
	)


def describe_wiki_page(name: str | None) -> str:
	doc = name and frappe.db.get_value(
		"Wiki Document", name, ["title", "route", "content", "is_group"], as_dict=True
	)
	if not doc:
		return _("Wiki page {0} not found. Use the ids from read_wiki_tree.").format(name)
	source_document = document_of_page(name)
	section = source_document and section_of(source_document, name)
	meta = [f"Wiki page '{doc.title}' `{name}` at /{doc.route}"]
	if section:
		meta.append(f"PDF pages: {page_range(section) or 'none'}.")
	if not doc.is_group:
		page_tags = _tag_labels_for_wiki_docs([name]).get(name, [])
		meta.append(f"Tags: {', '.join(page_tags) if page_tags else 'none'}.")
	if broken := broken_markup(doc.content or ""):
		meta.append(f"Broken markup: {broken}")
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


def links_to(wiki_documents: list[str]) -> str:
	"""Names the other pages of the wiki that link to these, so a rename or delete can be followed up."""
	routes = frappe.get_all(
		"Wiki Document", filters={"name": ["in", wiki_documents], "route": ["is", "set"]}, pluck="route"
	)
	space = routes and space_of_page(wiki_documents[0])
	root = space and frappe.db.get_value("Wiki Space", space, "root_group")
	if not root:
		return ""
	pages = get_descendants_of("Wiki Document", root, ignore_permissions=True)
	others = frappe.get_all(
		"Wiki Document",
		filters={"name": ["in", [page for page in pages if page not in wiki_documents] or [""]]},
		fields=["name", "title", "content"],
		order_by="lft asc",
	)
	notes = []
	for route in routes:
		linking = [
			f"'{page.title}' `{page.name}`"
			for page in others
			if any(f"(/{route}{end}" in (page.content or "") for end in ")#")
		]
		if linking:
			notes.append(
				_("`/{0}` is still linked on {1}. Update it there.").format(route, ", ".join(linking))
			)
	return "".join(f" {note}" for note in notes)


def write_page(
	ctx: Ctx,
	imp,
	wiki_document: str,
	content: str,
	what: str,
	instruction: str | None = None,
	spot: str | None = None,
) -> str:
	"""Write the page and record it as an undoable change. Returns the result text. `spot` is the
	id of the review spot the change is for."""
	before = frappe.db.get_value("Wiki Document", wiki_document, "content") or ""
	if content == before:
		return _("Nothing changed: the page already reads like that.")
	spot = spot or next((a.get("name") for a in ctx.attachments if a.get("type") == "spot"), None)
	found = spot_on_page(imp, wiki_document, spot)
	after = store.set_wiki_content(wiki_document, content)
	title = frappe.db.get_value("Wiki Document", wiki_document, "title")
	record(imp, f"{what} on '{title}'", wiki_document, before, after, instruction, found)
	done = _("{0} on '{1}' ({2} to {3} chars). The user can undo it from the review's Done list.").format(
		what, title, len(before), len(after)
	)
	broken = broken_markup(after)
	markup = (
		_("Broken markup left on the page: {0}").format(broken) if broken else _("No broken markup left.")
	)
	settled = f" {spot_state(imp, spot, found)}" if spot else ""
	return f"{done} {markup}{settled}"


def spot_state(imp, spot: str, found: dict | None) -> str:
	from wikify.engine.review.queue import ReviewQueue

	if not found:
		return _("Spot {0} is not on this page, so this edit does not settle it.").format(spot)
	still_open = any(issue["id"] == spot for issue in ReviewQueue(imp.source_document).open)
	return _("The review spot is still open.") if still_open else _("The review spot is now fixed.")


def record(
	imp,
	summary: str,
	wiki_document: str | None = None,
	before: str | None = None,
	after: str | None = None,
	instruction: str | None = None,
	spot: dict | None = None,
) -> None:
	"""Show the change in the review's Done list and in Logs. Only a content change keeps
	the text before and after, so only that one can be undone. A change made for a spot
	settles that spot."""
	from wikify.jobs._util import log

	store.add_review_decision(
		imp.source_document,
		spot
		or {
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


def spot_on_page(imp, wiki_document: str, issue_id: str | None) -> dict | None:
	"""The review spot the change is for, when it sits on this page."""
	from wikify.engine.review.queue import ReviewQueue

	found = issue_id and ReviewQueue(imp.source_document).find(issue_id)
	if not found:
		return None
	target = found["target"]
	pages = {target.get("wiki_document"), *(s["wiki_document"] for s in target.get("also_on", []))}
	return found if wiki_document in pages else None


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
	return write_page(ctx, imp, name, new, "Edited the page", spot=args.get("spot"))


def _add_page_image(ctx: Ctx, args: dict) -> str:
	name = args.get("wiki_document")
	try:
		imp = import_of_page(name)
		page_no = int(args.get("page_no"))
	except Refused as error:
		return str(error)
	except TypeError, ValueError:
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
		ctx,
		imp,
		name,
		f"{content.rstrip()}\n\n![Page {page_no}]({image})\n".lstrip(),
		f"Added PDF page {page_no} as an image",
		spot=args.get("spot"),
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
		ctx,
		imp,
		name,
		section_content(section, overrides),
		"Rewrote the page from the PDF",
		instruction or None,
		args.get("spot"),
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
	return _("Renamed '{0}' to '{1}'.").format(old, title) + links_to([name])


def _move_wiki_page(ctx: Ctx, args: dict) -> str:
	name, parent = args.get("wiki_document"), args.get("new_parent")
	try:
		imp = import_of_page(name)
		if import_of_page(parent, or_top_level=True).name != imp.name:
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
	wiki_api.reorder_draft_wiki_document(name, parent, siblings)
	title, parent_title = (frappe.db.get_value("Wiki Document", n, "title") for n in (name, parent))
	if wiki_api.is_top_level(parent):
		record(imp, f"Moved '{title}' to the top level", name)
		return _("Moved '{0}' to position {1} of the top level.").format(title, index + 1)
	record(imp, f"Moved '{title}' under '{parent_title}'", name)
	return _("Moved '{0}' under '{1}' at position {2}.").format(title, parent_title, index + 1)


def _create_wiki_page(ctx: Ctx, args: dict) -> str:
	parent, title = args.get("parent"), (args.get("title") or "").strip()
	if not title:
		return _("Provide a non-empty `title`.")
	try:
		imp = import_of_page(parent, or_top_level=True)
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
	title, links = frappe.db.get_value("Wiki Document", name, "title"), links_to([name])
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
	return _("Deleted '{0}'.").format(title) + links


def _bulk_edit_wiki_pages(ctx: Ctx, args: dict) -> str:
	wiki_docs = args.get("wiki_documents") or []
	if isinstance(wiki_docs, str):
		wiki_docs = [wiki_docs]
	find = args.get("find") or ""
	replace = args.get("replace")
	if not wiki_docs:
		return _("Provide one or more wiki page ids in `wiki_documents`.")
	if not find:
		return _("Provide the exact `find` text to replace.")
	if replace is None:
		return _("Provide `replace` (may be empty to delete matched text).")
	case_sensitive = args.get("case_sensitive", True)
	try:
		res = wiki_api.bulk_find_replace(
			wiki_documents=wiki_docs,
			find=find,
			replace=replace,
			case_sensitive=bool(case_sensitive),
			dry_run=False,
		)
	except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError) as exc:
		return str(exc)
	if not res["matched_pages"]:
		return _("No occurrences of '{0}' found in the selected {1} page(s). Nothing changed.").format(
			find, len(wiki_docs)
		)
	titles = ", ".join(f"'{p['title']}' ({p['matches']})" for p in res["pages"][:10])
	extra = f" and {res['matched_pages'] - 10} more" if res["matched_pages"] > 10 else ""
	return _(
		"Replaced {0} occurrence(s) across {1} page(s): {2}{3}. Each edit can be undone from the review's Done list."
	).format(res["total_matches"], res["matched_pages"], titles, extra)


def _bulk_move_wiki_pages(ctx: Ctx, args: dict) -> str:
	wiki_docs = args.get("wiki_documents") or []
	if isinstance(wiki_docs, str):
		wiki_docs = [wiki_docs]
	new_parent = args.get("new_parent")
	if not wiki_docs or not new_parent:
		return _("Provide `wiki_documents` and `new_parent`.")
	try:
		res = wiki_api.bulk_move_pages(wiki_documents=wiki_docs, new_parent=new_parent)
	except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError) as exc:
		return str(exc)
	if wiki_api.is_top_level(new_parent):
		return _("Moved {0} page(s) to the top level.").format(res["moved"])
	return _("Moved {0} page(s) under '{1}'.").format(res["moved"], res["parent_title"])


def _bulk_delete_wiki_pages(ctx: Ctx, args: dict) -> str:
	wiki_docs = args.get("wiki_documents") or []
	if isinstance(wiki_docs, str):
		wiki_docs = [wiki_docs]
	if not wiki_docs:
		return _("Provide one or more wiki page ids in `wiki_documents`.")
	links = links_to(wiki_docs)
	try:
		res = wiki_api.bulk_delete_pages(wiki_documents=wiki_docs)
	except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError) as exc:
		return str(exc)
	return _("Deleted {0} page(s).").format(res["deleted"]) + links


def _summarize_delete(tool_args: dict) -> str:
	return _("Delete the wiki page '{0}'. This cannot be undone.").format(_title(tool_args))


def _summarize_rewrite(tool_args: dict) -> str:
	return _("Read the PDF pages of '{0}' again with the vision model and replace the wiki page.").format(
		_title(tool_args)
	)


def _title(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	return (can_read_wiki_page(name) and frappe.db.get_value("Wiki Document", name, "title")) or name


def _summarize_bulk_delete(tool_args: dict) -> str:
	names = tool_args.get("wiki_documents") or []
	names = list(dict.fromkeys([names] if isinstance(names, str) else names))
	titles = ", ".join(f"'{_title({'wiki_document': name})}'" for name in names)
	return _("Delete these wiki pages: {0}. This cannot be undone.").format(titles)


def _wiki_page(description: str = "The wiki page id from read_wiki_tree.") -> dict:
	return {"type": "string", "description": description}


SPOT = {
	"type": "string",
	"description": "The id of the review spot this change fixes, so the spot is marked fixed.",
}

TOOLS = [
	Tool(
		name="read_wiki_tree",
		side="server",
		description="Read a document's draft wiki: every page and group with its id and PDF page range.",
		parameters={
			"type": "object",
			"properties": {"source_document": {"type": "string", "description": "The document's id."}},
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
				"spot": SPOT,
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
			"properties": {"wiki_document": _wiki_page(), "page_no": {"type": "integer"}, "spot": SPOT},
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
				"spot": SPOT,
			},
			"required": ["wiki_document"],
		},
		handler=_rewrite_wiki_page_from_pdf,
		confirm=True,
		confirm_summary=_summarize_rewrite,
		background=True,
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
				"new_parent": _wiki_page("The id of the group to move into, or of the top level."),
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
				"parent": _wiki_page("The id of the group to add it to, or of the top level."),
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
		confirm_summary=_summarize_delete,
		mutates=True,
	),
	Tool(
		name="bulk_edit_wiki_pages",
		side="server",
		description=(  # nosemgrep
			"Find and replace text across multiple draft wiki pages in one call. "
			"Each modified page is recorded as an undoable review change."
		),
		parameters={
			"type": "object",
			"properties": {
				"wiki_documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Wiki page ids to search and update.",
				},
				"find": {"type": "string", "description": "Text to find."},
				"replace": {"type": "string", "description": "Replacement text (empty string to delete)."},
				"case_sensitive": {
					"type": "boolean",
					"description": "Match case (default true).",
				},
			},
			"required": ["wiki_documents", "find", "replace"],
		},
		handler=_bulk_edit_wiki_pages,
		mutates=True,
	),
	Tool(
		name="bulk_move_wiki_pages",
		side="server",
		description="Move multiple draft wiki pages under one destination group page.",
		parameters={
			"type": "object",
			"properties": {
				"wiki_documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Wiki page ids to move.",
				},
				"new_parent": _wiki_page("The id of the group to move them into."),
			},
			"required": ["wiki_documents", "new_parent"],
		},
		handler=_bulk_move_wiki_pages,
		mutates=True,
	),
	Tool(
		name="bulk_delete_wiki_pages",
		side="server",
		description="Delete multiple draft wiki pages (and groups whose children are also included). Requires confirmation.",
		parameters={
			"type": "object",
			"properties": {
				"wiki_documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Wiki page ids to delete.",
				},
			},
			"required": ["wiki_documents"],
		},
		handler=_bulk_delete_wiki_pages,
		confirm=True,
		confirm_summary=_summarize_bulk_delete,
		mutates=True,
	),
]

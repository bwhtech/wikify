"""Wiki tools: read and change the draft wiki of a document in review. The draft wiki is
the content; Source Pages and Source Sections are read-only evidence once it exists.

Content writes record a `Wikify Review Decision` with the page before and after, so the
user can undo them from the review's Done list, the same as a fix applied by button."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.nestedset import get_descendants_of

from wikify import categories
from wikify.agent import cards
from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import as_document_text, as_texts, find_document, page_bullets, page_label
from wikify.api import wiki as wiki_api
from wikify.api.permission import (
	can_edit_wiki_space,
	can_read_wiki_page,
	can_read_wiki_space,
)
from wikify.engine import spend, store
from wikify.errors import AiStoppedError, note_failure

BODY_LIMIT = 6000


class Refused(frappe.ValidationError):
	pass


def apply_edit(old: str, tool_args: dict) -> tuple[str | None, str | None]:
	"""The find and replace contract: (new_body, None) or (None, error)."""
	finds = tool_args.get("edits") or tool_args.get("find") is not None
	mode = tool_args.get("mode") or ("find_replace" if finds else "replace")

	if mode == "find_replace":
		body = old
		for edit in tool_args.get("edits") or [tool_args]:
			body, error = _replace_once(body, edit.get("find") or "", edit.get("replace"))
			if error:
				return None, error
		return body, None
	if mode == "replace":
		content = tool_args.get("content")
		if content is None:
			return None, _("Provide `content` (the full new markdown body) for replace mode.")
		return content, None
	return None, _("`mode` must be 'replace' or 'find_replace'.")


def _replace_once(body: str, find: str, replace: str | None) -> tuple[str | None, str | None]:
	if not find:
		return None, _("Provide the exact `find` text (and `replace`) for find_replace mode.")
	if replace is None:
		return None, _("Provide `replace` (may be empty to delete the matched text).")
	count = body.count(find)
	if count != 1:
		return None, _(
			"find_replace needs exactly ONE occurrence; found {0}. Nothing was changed. "
			"Include more surrounding context in `find` to make it unique."
		).format(count)
	return body.replace(find, replace, 1), None


def import_of_page(wiki_document: str, or_top_level: bool = False):
	"""The import whose draft wiki holds the page. Refuses unless it can be edited. The top level
	holds the pages, so it is a place to put one but never a page to change."""
	from wiki.api.wiki_space import _get_wiki_space_for_document

	if not (wiki_document and frappe.db.exists("Wiki Document", wiki_document)):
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


def _read_wiki_tree(tool_args: dict) -> str:
	source_document = find_document(tool_args.get("source_document"))
	return f"Draft wiki of {source_document}:\n{render_wiki_tree(source_document)}"


def _read_wiki_page(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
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


def describe_wiki_page(name: str | None, limit: int = BODY_LIMIT) -> str:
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
	body = body if len(body) <= limit else body[:limit] + "\n… (truncated)"
	return "\n".join(meta) + "\n\n" + as_document_text(body)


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


def _edit_wiki_page(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	try:
		imp, new = _edited(tool_args)
	except Refused as error:
		return str(error)
	return write_page(imp, name, new, "Edited the page", spot=tool_args.get("spot"))


def _edited(tool_args: dict) -> tuple:
	"""The import, and the page's text after the edit."""
	name = tool_args.get("wiki_document")
	imp = import_of_page(name)
	new, error = apply_edit(_content(name), tool_args)
	if error:
		raise Refused(error)
	return imp, new


def _content(name: str) -> str:
	return frappe.db.get_value("Wiki Document", name, "content") or ""


def _add_page_image(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	try:
		imp, page_no, content = _with_image(tool_args)
	except Refused as error:
		return str(error)
	return write_page(imp, name, content, f"Added PDF page {page_no} as an image", spot=tool_args.get("spot"))


def _with_image(tool_args: dict) -> tuple:
	"""The import, the PDF page number, and the wiki page's text with the image at its end."""
	name = tool_args.get("wiki_document")
	imp = import_of_page(name)
	try:
		page_no = int(tool_args.get("page_no"))
	except TypeError, ValueError:
		raise Refused(_("Provide the PDF `page_no`.")) from None
	image = frappe.db.get_value(
		"Source Page", {"source_document": imp.source_document, "page_no": page_no}, "image"
	)
	if not image:
		raise Refused(_("Page {0} has no image.").format(page_no))
	content = _content(name)
	if image in content:
		raise Refused(_("The page already shows the image of PDF page {0}.").format(page_no))
	return imp, page_no, f"{content.rstrip()}\n\n![Page {page_no}]({image})\n".lstrip()


def _rewrite_wiki_page_from_pdf(tool_args: dict) -> str:
	from wikify.engine.reparse import reparse_page
	from wikify.engine.review.suggestions import section_content
	from wikify.jobs._util import project_context

	name = tool_args.get("wiki_document")
	instruction = (tool_args.get("instruction") or "").strip()
	try:
		imp, section, pdf_path = _rebuildable(name)
	except Refused as error:
		return str(error)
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
	except (ValueError, RuntimeError, AiStoppedError) as error:
		return _("Re-reading the PDF failed: {0}").format(note_failure(error))
	return write_page(
		imp,
		name,
		section_content(section, overrides),
		"Rewrote the page from the PDF",
		instruction or None,
		tool_args.get("spot"),
	)


def _rebuildable(name: str) -> tuple:
	"""The import, the section and the PDF that the page can be read from again."""
	from wikify.engine.review.suggestions import can_rebuild

	imp = import_of_page(name)
	section = section_of(imp.source_document, name)
	if not section or not can_rebuild(section):
		raise Refused(
			_(
				"This page cannot be rebuilt from the PDF: it is a group, has no PDF pages, or shares a "
				"PDF page with another page. Edit it with edit_wiki_page instead."
			)
		)
	pdf_path = store.get_import_pdf_path(imp.source_document)
	if not pdf_path:
		raise Refused(_("The source PDF of this document is missing."))
	return imp, section, pdf_path


def _rename_wiki_page(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	try:
		imp, title = _new_title(tool_args)
	except Refused as error:
		return str(error)
	doc = frappe.get_doc("Wiki Document", name)
	old, doc.title = doc.title, title
	doc.save(ignore_permissions=True)
	record(imp, f"Renamed '{old}' to '{title}'", name)
	return _("Renamed '{0}' to '{1}'.").format(old, title) + links_to([name])


def _new_title(tool_args: dict) -> tuple:
	title = (tool_args.get("title") or "").strip()
	if not title:
		raise Refused(_("Provide a non-empty `title`."))
	return import_of_page(tool_args.get("wiki_document")), title


def _move_wiki_page(tool_args: dict) -> str:
	name, parent = tool_args.get("wiki_document"), tool_args.get("new_parent")
	try:
		imp, siblings, index = _new_place(tool_args)
	except Refused as error:
		return str(error)
	siblings.insert(index, name)
	wiki_api.move_draft_pages([name], parent, siblings)
	title, parent_title = (frappe.db.get_value("Wiki Document", n, "title") for n in (name, parent))
	if wiki_api.is_top_level(parent):
		record(imp, f"Moved '{title}' to the top level", name)
		return _("Moved '{0}' to position {1} of the top level.").format(title, index + 1)
	record(imp, f"Moved '{title}' under '{parent_title}'", name)
	return _("Moved '{0}' under '{1}' at position {2}.").format(title, parent_title, index + 1)


def _new_place(tool_args: dict) -> tuple:
	"""The import, the other pages of the new parent, and the page's position among them."""
	name, parent = tool_args.get("wiki_document"), tool_args.get("new_parent")
	imp = import_of_page(name)
	if import_of_page(parent, or_top_level=True).name != imp.name:
		raise Refused(_("The new parent must be in the same wiki."))
	if not frappe.db.get_value("Wiki Document", parent, "is_group"):
		raise Refused(_("The new parent must be a group page."))
	if parent == name or parent in get_descendants_of("Wiki Document", name, ignore_permissions=True):
		raise Refused(_("A page cannot move under itself."))
	siblings = frappe.get_all(
		"Wiki Document",
		filters={"parent_wiki_document": parent, "name": ["!=", name]},
		order_by="sort_order asc, lft asc",
		pluck="name",
	)
	index = tool_args.get("index")
	try:
		index = len(siblings) if index is None else max(0, min(int(index), len(siblings)))
	except TypeError, ValueError:
		raise Refused(_("`index` must be a number. 0 is the first place.")) from None
	return imp, siblings, index


def _create_wiki_page(tool_args: dict) -> str:
	try:
		imp, values = _new_page(tool_args)
	except Refused as error:
		return str(error)
	doc = frappe.get_doc({"doctype": "Wiki Document", "is_published": 0, **values}).insert(
		ignore_permissions=True
	)
	record(imp, f"Created the page '{doc.title}'", doc.name)
	return _("Created '{0}' `{1}`.").format(doc.title, doc.name)


def _new_page(tool_args: dict) -> tuple:
	parent, title = tool_args.get("parent"), (tool_args.get("title") or "").strip()
	if not title:
		raise Refused(_("Provide a non-empty `title`."))
	imp = import_of_page(parent, or_top_level=True)
	if not frappe.db.get_value("Wiki Document", parent, "is_group"):
		raise Refused(_("The parent must be a group page."))
	is_group = 1 if tool_args.get("is_group") else 0
	return imp, {
		"title": title,
		"parent_wiki_document": parent,
		"is_group": is_group,
		"content": tool_args.get("content") or ("" if is_group else f"# {title}\n"),
	}


def _delete_wiki_page(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	try:
		imp = _import_of_empty_page(name)
	except Refused as error:
		return str(error)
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


def _import_of_empty_page(name: str):
	imp = import_of_page(name)
	if frappe.db.exists("Wiki Document", {"parent_wiki_document": name}):
		raise Refused(_("This group still holds pages. Move or delete them first."))
	return imp


def _bulk_edit_wiki_pages(tool_args: dict) -> str:
	try:
		res = _replace_in_pages(tool_args, dry_run=False)
	except Refused as error:
		return str(error)
	titles = ", ".join(f"'{p['title']}' ({p['matches']})" for p in res["pages"][:10])
	extra = f" and {res['matched_pages'] - 10} more" if res["matched_pages"] > 10 else ""
	return _(
		"Replaced {0} occurrence(s) across {1} page(s): {2}{3}. Each edit can be undone from the review's Done list."
	).format(res["total_matches"], res["matched_pages"], titles, extra)


def _replace_in_pages(tool_args: dict, *, dry_run: bool) -> dict:
	names = _page_ids(tool_args)
	find, replace = tool_args.get("find") or "", tool_args.get("replace")
	if not find:
		raise Refused(_("Provide the exact `find` text to replace."))
	if replace is None:
		raise Refused(_("Provide `replace` (may be empty to delete matched text)."))
	found = wiki_api.bulk_find_replace(
		wiki_documents=names,
		find=find,
		replace=replace,
		case_sensitive=bool(tool_args.get("case_sensitive", True)),
		dry_run=dry_run,
	)
	if not found["matched_pages"]:
		raise Refused(
			_("No occurrences of '{0}' found in the selected {1} page(s). Nothing changed.").format(
				find, len(names)
			)
		)
	return found


def _page_ids(tool_args: dict) -> list[str]:
	names = as_texts(tool_args.get("wiki_documents"))
	if not names:
		raise Refused(_("Provide one or more wiki page ids in `wiki_documents`."))
	return names


def _bulk_move_wiki_pages(tool_args: dict) -> str:
	new_parent = tool_args.get("new_parent")
	res = wiki_api.bulk_move_pages(wiki_documents=_page_ids(tool_args), new_parent=new_parent)
	if wiki_api.is_top_level(new_parent):
		return _("Moved {0} page(s) to the top level.").format(res["moved"])
	return _("Moved {0} page(s) under '{1}'.").format(res["moved"], res["parent_title"])


def _bulk_delete_wiki_pages(tool_args: dict) -> str:
	names = _page_ids(tool_args)
	links = links_to(names)
	res = wiki_api.bulk_delete_pages(wiki_documents=names)
	return _("Deleted {0} page(s).").format(res["deleted"]) + links


def _edit_card(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	imp, new = _edited(tool_args)
	before = _content(name)
	if new == before:
		raise Refused(_("Nothing changed: the page already reads like that."))
	return "\n\n".join(
		[
			_("Change the wiki page {0}:").format(page_label(name)),
			cards.diff(before, new),
			_settles(imp, tool_args) + _("You can undo it from Done."),
		]
	)


def _image_card(tool_args: dict) -> str:
	imp, page_no, _content_after = _with_image(tool_args)
	return "\n\n".join(
		[
			_("Add a picture of PDF page {0} at the end of the wiki page {1}.").format(
				page_no, page_label(tool_args["wiki_document"])
			),
			_settles(imp, tool_args) + _("You can undo it from Done."),
		]
	)


def _rewrite_card(tool_args: dict) -> str:
	name = tool_args.get("wiki_document")
	imp, section, _pdf_path = _rebuildable(name)
	spend.assert_allowed()
	told = " ".join((tool_args.get("instruction") or "").split())
	lines = [
		_("Read PDF {0} again with the vision model and replace the wiki page {1} with the result.").format(
			page_range(section), page_label(name)
		),
		_("The model is told: {0}").format(cards.quote(told)) if told else "",
		_settles(imp, tool_args)
		+ _("Earlier edits to the page are lost. It is slow and costs money. You can undo it from Done."),
	]
	return "\n\n".join(line for line in lines if line)


def _settles(imp, tool_args: dict) -> str:
	found = spot_on_page(imp, tool_args["wiki_document"], tool_args.get("spot"))
	return (
		_("It also settles the review spot {0}.").format(cards.quote(found["title"])) + " " if found else ""
	)


def _rename_card(tool_args: dict) -> str:
	_imp, title = _new_title(tool_args)
	return _("Rename the wiki page {0} to {1}. {2}").format(
		page_label(tool_args["wiki_document"]), cards.quote(title), _no_undo()
	)


def _move_card(tool_args: dict) -> str:
	_imp, _siblings, index = _new_place(tool_args)
	name, parent = tool_args["wiki_document"], tool_args["new_parent"]
	# With no index, an earlier move into the same group would change the number on this card.
	where = _("at the end") if tool_args.get("index") is None else _("at position {0}").format(index + 1)
	return _("Move the wiki page {0} from {1} to {2}, {3}. {4}").format(
		page_label(name),
		_place(frappe.db.get_value("Wiki Document", name, "parent_wiki_document")),
		_place(parent),
		where,
		_no_undo(),
	)


def _create_card(tool_args: dict) -> str:
	_imp, values = _new_page(tool_args)
	what = _("Add the group {0} to {1}.") if values["is_group"] else _("Add the wiki page {0} to {1}.")
	return "\n\n".join(
		[
			what.format(cards.quote(values["title"]), _place(values["parent_wiki_document"])),
			*(["\n".join(cards.marked("+", values["content"]))] if values["content"] else []),
			_("Done has no Undo for this, but you can delete the page."),
		]
	)


def _delete_card(tool_args: dict) -> str:
	_import_of_empty_page(tool_args.get("wiki_document"))
	return _("Delete the wiki page {0}. This cannot be undone.").format(
		page_label(tool_args["wiki_document"])
	)


def _bulk_edit_card(tool_args: dict) -> str:
	found = _replace_in_pages(tool_args, dry_run=True)
	any_case = "" if tool_args.get("case_sensitive", True) else " " + _("Capital letters do not matter.")
	change = [*cards.marked("-", tool_args["find"]), *cards.marked("+", tool_args["replace"])]
	what = (
		_("Replace this text in {0} place(s) on {1} wiki page(s).{2}")
		if tool_args["replace"]
		else _("Remove this text in {0} place(s) on {1} wiki page(s).{2}")
	)
	return "\n\n".join(
		[
			what.format(found["total_matches"], found["matched_pages"], any_case),
			"\n".join(change),
			page_bullets([(page["name"], f": {page['matches']}") for page in found["pages"]]),
			_("You can undo each page from Done."),
		]
	)


def _bulk_move_card(tool_args: dict) -> str:
	names, parent = _page_ids(tool_args), tool_args.get("new_parent")
	wiki_api.check_move(names, parent)
	return "\n\n".join(
		[
			_("Move {0} wiki page(s) to {1}:").format(len(names), _place(parent)),
			page_bullets([(name, "") for name in names]),
			_no_undo(),
		]
	)


def _bulk_delete_card(tool_args: dict) -> str:
	names = _page_ids(tool_args)
	wiki_api.check_delete(names)
	return "\n\n".join(
		[
			_("Delete {0} wiki page(s). This cannot be undone.").format(len(names)),
			page_bullets([(name, "") for name in names]),
		]
	)


def _place(parent: str) -> str:
	what = _("the top level of {0}") if wiki_api.is_top_level(parent) else _("the group {0}")
	return what.format(page_label(parent))


def _no_undo() -> str:
	return _("Done has no Undo for this.")


def _wiki_page(description: str = "The wiki page id from read_wiki_tree.") -> dict:
	return {"type": "string", "description": description}


SPOT = {
	"type": "string",
	"description": "The id of the review spot this change fixes, so the spot is marked fixed.",
}

TOOLS = [
	Tool(
		name="read_wiki_tree",
		description="Read a document's draft wiki: every page and group with its id and PDF page range.",
		parameters={
			"type": "object",
			"properties": {"source_document": {"type": "string", "description": "The document's id."}},
			"required": ["source_document"],
		},
		handler=_read_wiki_tree,
	),
	Tool(
		name="read_wiki_page",
		description="Read one draft wiki page: its markdown, PDF pages, tags and any broken markup.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page()},
			"required": ["wiki_document"],
		},
		handler=_read_wiki_page,
	),
	Tool(
		name="edit_wiki_page",
		description=(  # nosemgrep
			"Change a draft wiki page. `find_replace` mode (default when `find` is given) replaces "
			"one exact, unique piece of text; `replace` mode sets the whole page from `content`. "
			"For several changes on one page, pass them all in `edits`, so the user approves one card."
		),
		parameters={
			"type": "object",
			"properties": {
				"wiki_document": _wiki_page(),
				"mode": {"type": "string", "enum": ["find_replace", "replace"]},
				"find": {"type": "string"},
				"replace": {"type": "string"},
				"edits": {
					"type": "array",
					"items": {
						"type": "object",
						"properties": {"find": {"type": "string"}, "replace": {"type": "string"}},
						"required": ["find", "replace"],
					},
					"description": "Several find and replace changes, made in this order.",
				},
				"content": {"type": "string"},
				"spot": SPOT,
			},
			"required": ["wiki_document"],
		},
		handler=_edit_wiki_page,
		card=_edit_card,
		mutates=True,
	),
	Tool(
		name="add_page_image",
		description="Add the picture of one PDF page to the end of a wiki page, so nothing on that PDF page is lost.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page(), "page_no": {"type": "integer"}, "spot": SPOT},
			"required": ["wiki_document", "page_no"],
		},
		handler=_add_page_image,
		card=_image_card,
		mutates=True,
	),
	Tool(
		name="rewrite_wiki_page_from_pdf",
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
		card=_rewrite_card,
		background=True,
		mutates=True,
	),
	Tool(
		name="rename_wiki_page",
		description="Rename a draft wiki page or group.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page(), "title": {"type": "string"}},
			"required": ["wiki_document", "title"],
		},
		handler=_rename_wiki_page,
		card=_rename_card,
		mutates=True,
	),
	Tool(
		name="move_wiki_page",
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
		card=_move_card,
		mutates=True,
	),
	Tool(
		name="create_wiki_page",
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
		card=_create_card,
		mutates=True,
	),
	Tool(
		name="delete_wiki_page",
		description="Delete a draft wiki page, or an empty group.",
		parameters={
			"type": "object",
			"properties": {"wiki_document": _wiki_page()},
			"required": ["wiki_document"],
		},
		handler=_delete_wiki_page,
		card=_delete_card,
		mutates=True,
	),
	Tool(
		name="bulk_edit_wiki_pages",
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
					"description": f"Wiki page ids to search and update, at most {wiki_api.MAX_BULK_PAGES}.",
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
		card=_bulk_edit_card,
		mutates=True,
	),
	Tool(
		name="bulk_move_wiki_pages",
		description="Move multiple draft wiki pages under one destination group page.",
		parameters={
			"type": "object",
			"properties": {
				"wiki_documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": f"Wiki page ids to move, at most {wiki_api.MAX_BULK_PAGES}.",
				},
				"new_parent": _wiki_page("The id of the group to move them into."),
			},
			"required": ["wiki_documents", "new_parent"],
		},
		handler=_bulk_move_wiki_pages,
		card=_bulk_move_card,
		mutates=True,
	),
	Tool(
		name="bulk_delete_wiki_pages",
		description="Delete multiple draft wiki pages (and groups whose children are also included).",
		parameters={
			"type": "object",
			"properties": {
				"wiki_documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": f"Wiki page ids to delete, at most {wiki_api.MAX_BULK_PAGES}.",
				},
			},
			"required": ["wiki_documents"],
		},
		handler=_bulk_delete_wiki_pages,
		card=_bulk_delete_card,
		mutates=True,
	),
]

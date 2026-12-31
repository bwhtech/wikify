"""The Pages tab: draft wiki page rendering, space tags, and bulk page actions."""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils.nestedset import get_ancestors_of, get_descendants_of
from wiki.wiki.markdown import render_markdown

from wikify import categories
from wikify.api.permission import can_edit_wiki_space, can_read_wiki_page, can_read_wiki_space
from wikify.engine import store

SHOWN_TITLES = 5
MAX_BULK_PAGES = 200


@frappe.whitelist()
def render_wiki_page(wiki_document: str) -> dict:
	"""One page of an import's wiki, rendered the way the Wiki app renders it."""
	doc = frappe.get_doc("Wiki Document", wiki_document)
	if not can_read_wiki_page(doc.name):
		frappe.throw(_("You are not allowed to read this wiki page."), frappe.PermissionError)
	section = _section_shown_on(doc)
	editable_section = section if section and not doc.is_group else None
	return {
		"name": doc.name,
		"title": doc.title,
		"route": doc.route,
		"html": render_markdown(doc.content or ""),
		"page_start": section and section.page_start,
		"page_end": section and section.page_end,
		"section": editable_section and editable_section.name,
		"tags": categories.get_values([editable_section.name], categories.SECTION).get(
			editable_section.name, {}
		)
		if editable_section
		else {},
		"can_write": _can_write_section(editable_section) if editable_section else False,
	}


@frappe.whitelist(methods=["GET"])
def get_source_page_text(source_document: str, page_no: int) -> str:
	"""The text read from one PDF page, as HTML, for people who cannot read its image."""
	page = store.get_page(source_document, page_no)
	if not page or not frappe.has_permission("Source Page", "read", doc=page.name):
		frappe.throw(_("Page {0} not found.").format(page_no), frappe.DoesNotExistError)
	return render_markdown(page.canonical_markdown or page.baseline_markdown or "")


def _assert_space_readable(wiki_space: str) -> None:
	if not frappe.db.exists("Wiki Space", wiki_space):
		frappe.throw(_("Wiki Space {0} not found.").format(wiki_space), frappe.DoesNotExistError)
	if not can_read_wiki_space(wiki_space):
		frappe.throw(_("You are not allowed to read this wiki."), frappe.PermissionError)


@frappe.whitelist(methods=["GET"])
def get_wiki_tree(wiki_space: str) -> dict:
	"""The page tree of an import's wiki, for users with no role in the Wiki app."""
	from wiki.api.wiki_space import _build_wiki_tree_for_api

	_assert_space_readable(wiki_space)
	root_group = frappe.db.get_value("Wiki Space", wiki_space, "root_group")
	pages = root_group and get_descendants_of("Wiki Document", root_group, ignore_permissions=True)
	return {
		"root_group": root_group,
		# In a space that several documents share, the group that holds this document's pages.
		"document_group": frappe.db.get_value(
			"Source Document",
			{"wiki_space": wiki_space, "wiki_root_group": ["not in", [root_group, ""]]},
			"wiki_root_group",
		),
		"group_texts": list(group_texts(pages or [])),
		"children": _build_wiki_tree_for_api(pages) if pages else [],
	}


@frappe.whitelist(methods=["GET"])
def get_space_route(wiki_space: str) -> str:
	_assert_space_readable(wiki_space)
	return frappe.db.get_value("Wiki Space", wiki_space, "route")


@frappe.whitelist(methods=["GET"])
def get_space_tags(wiki_space: str) -> dict[str, list[dict]]:
	"""Map each Wiki Document in `wiki_space` to its section's page-level tag labels,
	scoped to the imports the current user can read."""
	_assert_space_readable(wiki_space)
	sources = frappe.get_all("Source Document", filters={"wiki_space": wiki_space}, pluck="name")
	if not sources:
		return {}
	readable_sources = frappe.get_list(
		categories.IMPORT,
		filters={"source_document": ["in", sources]},
		pluck="source_document",
		limit_page_length=0,
	)
	if not readable_sources:
		if not frappe.has_permission("Source Document", "read"):
			frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
		return {}
	page_filters = frappe.get_all(
		"Wikify Filter",
		filters={"level": categories.PAGE_LEVEL},
		pluck="name",
		order_by="sort_order asc, label asc",
	)
	if not page_filters:
		return {}
	# Check non-empty markdown in SQL so we never load full section text for the tree.
	sections = frappe.db.sql(
		"""select name, wiki_document, is_group,
		(trim(coalesce(markdown, '')) != '') as has_body
		from `tabSource Section`
		where source_document in %(sources)s
		and wiki_document is not null and wiki_document != ''""",
		{"sources": tuple(readable_sources)},
		as_dict=True,
	)
	if not sections:
		return {}
	pages_by_section = _content_pages_light(sections)
	values_by_section = categories.get_values(list(pages_by_section), categories.SECTION)
	labels = dict(
		frappe.get_all(
			"Wikify Category",
			filters={"filter": ["in", page_filters]},
			fields=["name", "label"],
			as_list=True,
		)
	)
	result: dict[str, list[dict]] = {}
	for section_name, wiki_doc in pages_by_section.items():
		section_vals = values_by_section.get(section_name, {})
		tags = [
			{"name": cat_name, "label": labels[cat_name], "filter": filter_name}
			for filter_name in page_filters
			for cat_name in section_vals.get(filter_name, [])
			if cat_name in labels
		]
		if tags:
			result[wiki_doc] = tags
	return result


def _content_pages_light(sections: list[dict]) -> dict[str, str]:
	"""Like `store.wiki_content_pages`, using `has_body` instead of loading full markdown."""
	own_body = {s.wiki_document: s.name for s in sections if s.is_group and s.has_body}
	pages = {s.name: s.wiki_document for s in sections if not s.is_group}
	if own_body:
		overviews = frappe.get_all(
			"Wiki Document",
			filters={"parent_wiki_document": ["in", list(own_body)], "is_group": 0},
			fields=["name", "parent_wiki_document", "route"],
		)
		for doc in overviews:
			section = own_body[doc.parent_wiki_document]
			if (doc.route or "").endswith(f"-{section}"):
				pages[section] = doc.name
	return pages


def _section_shown_on(doc) -> dict | None:
	"""The Source Section whose text the page shows. A group's own text sits on an
	Overview child page, whose route ends in the section name."""
	fields = ["name", "source_document", "page_start", "page_end"]
	section = frappe.db.get_value("Source Section", {"wiki_document": doc.name}, fields, as_dict=True)
	if section or doc.is_group or not doc.parent_wiki_document:
		return section
	group = frappe.db.get_value(
		"Source Section", {"wiki_document": doc.parent_wiki_document}, fields, as_dict=True
	)
	return group if group and doc.route.endswith(f"-{group.name}") else None


def _can_write_section(section: dict) -> bool:
	import_name = frappe.db.get_value(categories.IMPORT, {"source_document": section.source_document}, "name")
	if import_name:
		return bool(frappe.has_permission(categories.IMPORT, "write", doc=import_name))
	return bool(frappe.has_permission(categories.SECTION, "write", doc=section.name))


def _as_list(value: list[str] | str | None) -> list[str]:
	if value is None:
		return []
	if isinstance(value, str):
		parsed = frappe.parse_json(value)
		return list(parsed) if isinstance(parsed, list) else ([parsed] if parsed else [])
	return list(value)


def editable_imports(names: list[str]) -> dict:
	"""The In Review Wikify Import that owns each page. Raises unless the user may change them all."""
	if len(names) > MAX_BULK_PAGES:
		frappe.throw(
			_("You can change at most {0} pages at a time, but {1} are selected. Nothing changed.").format(
				MAX_BULK_PAGES, len(names)
			)
		)
	spaces = {name: _space_of(name) for name in names}
	imports = {space: _editable_import_of(space) for space in dict.fromkeys(spaces.values())}
	return {name: imports[space] for name, space in spaces.items()}


def _space_of(wiki_document: str) -> str:
	from wiki.api.wiki_space import _get_wiki_space_for_document

	if not frappe.db.exists("Wiki Document", wiki_document):
		frappe.throw(_("Wiki page {0} not found.").format(wiki_document), frappe.DoesNotExistError)
	space = _get_wiki_space_for_document(wiki_document)
	if not space or not frappe.db.exists(categories.IMPORT, {"wiki_space": space}):
		frappe.throw(_("Page {0} is not in a Wikify draft wiki.").format(wiki_document))
	return space


def _editable_import_of(space: str):
	imp = frappe.get_doc(categories.IMPORT, {"wiki_space": space})
	imp.check_permission("write")
	if not can_edit_wiki_space(space):
		frappe.throw(_("You are not allowed to change this wiki."), frappe.PermissionError)
	if imp.status != "In Review":
		frappe.throw(_("This wiki is {0}. Only a draft in review can be changed here.").format(imp.status))
	return imp


def is_top_level(wiki_document: str) -> bool:
	"""Whether this is the hidden group that holds all of a wiki's pages."""
	return bool(frappe.db.exists("Wiki Space", {"root_group": wiki_document}))


def _record_bulk_decision(
	imp,
	summary: str,
	wiki_document: str | None = None,
	before: str | None = None,
	after: str | None = None,
) -> None:
	store.add_review_decision(
		imp.source_document,
		{
			"id": f"bulk:{frappe.generate_hash(length=10)}",
			"code": "bulk",
			"title": summary,
			"target": {"doctype": "Wiki Document", "name": wiki_document},
			"fingerprint": "",
		},
		"applied",
		outcome=summary,
		wiki_document=wiki_document,
		content_before=before,
		content_after=after,
	)


def _log_bulk_edit(
	imp, summary: str, wiki_document: str | None = None, titles: list[str] | None = None
) -> None:
	from wikify.jobs._util import log

	meta = {"wiki_document": wiki_document, "titles": titles}
	log(imp.name, "info", "review", summary, meta=meta, event="bulk_edit", commit=False)


def named(titles: list[str]) -> str:
	shown = titles[:SHOWN_TITLES]
	if len(titles) > SHOWN_TITLES:
		shown = [*shown, _("{0} more").format(len(titles) - SHOWN_TITLES)]
	return f"{len(titles)} page{'' if len(titles) == 1 else 's'} ({', '.join(shown)})"


def _replace_text(content: str, find: str, replace: str, case_sensitive: bool) -> tuple[str, int]:
	if case_sensitive:
		count = content.count(find)
		return (content.replace(find, replace) if count else content), count
	pattern = re.compile(re.escape(find), re.IGNORECASE)
	return pattern.subn(lambda _match: replace, content)


@frappe.whitelist(methods=["POST"])
def bulk_find_replace(
	wiki_documents: list[str] | str,
	find: str,
	replace: str = "",
	case_sensitive: bool = True,
	dry_run: bool = False,
) -> dict:
	"""Find and replace text across multiple draft wiki pages in review.
	When `dry_run` is truthy, returns match counts without writing."""
	from wiki.api.wiki_space import flush_pending_revision_syncs

	names = list(dict.fromkeys(_as_list(wiki_documents)))
	if not find:
		frappe.throw(_("Provide text to find."))
	if not names:
		return {"matched_pages": 0, "total_matches": 0, "pages": []}

	case_flag = bool(frappe.utils.cint(case_sensitive))
	preview_only = bool(frappe.utils.cint(dry_run))
	imports_by_page = editable_imports(names)
	docs = {
		row.name: row
		for row in frappe.get_all(
			"Wiki Document",
			filters={"name": ["in", names]},
			fields=["name", "title", "content", "is_group"],
		)
	}

	matched_pages: list[dict] = []
	changes: list[tuple] = []
	for name in names:
		doc = docs.get(name)
		if not doc or doc.is_group:
			continue
		before = doc.content or ""
		after, count = _replace_text(before, find, replace or "", case_flag)
		if not count:
			continue
		matched_pages.append({"name": name, "title": doc.title, "matches": count})
		if after != before:
			summary = f"Bulk replaced '{find}' on '{doc.title}' ({count} match{'es' if count != 1 else ''})"
			changes.append((imports_by_page[name], summary, name, before, after))

	if changes and not preview_only:
		for imp, summary, name, before, after in changes:
			saved_after = store.set_wiki_content(name, after)
			_record_bulk_decision(imp, summary, name, before, saved_after)
			_log_bulk_edit(imp, summary, name)
		# The commit would do this too, but an error there gives the user no message.
		flush_pending_revision_syncs()

	return {
		"matched_pages": len(matched_pages),
		"total_matches": sum(page["matches"] for page in matched_pages),
		"pages": matched_pages,
	}


def move_draft_pages(names: list[str], new_parent: str, siblings: list[str]) -> None:
	"""The Wiki app's `reorder_wiki_documents` for many pages of one wiki, without its role check,
	which Wikify roles do not pass. `siblings` is every page of `new_parent` in its new order. The
	caller must have checked write access on the import."""
	from wiki.api.wiki_space import (
		_batch_update_sort_order,
		_get_wiki_space_for_document,
		_sync_main_revision_for_space,
		lock_wiki_space,
	)
	from wiki.frappe_wiki.doctype.wiki_document.wiki_document import (
		clear_wiki_tree_cache,
		lock_wiki_tree,
		rebuild_space_nested_set,
	)
	from wiki.permissions import assert_space_writable

	space = _get_wiki_space_for_document(new_parent)
	assert_space_writable(space)
	lock_wiki_space(space)
	lock_wiki_tree()
	frappe.db.set_value("Wiki Document", {"name": ["in", names]}, "parent_wiki_document", new_parent)
	_batch_update_sort_order(siblings)
	rebuild_space_nested_set(space)
	clear_wiki_tree_cache(space)
	_sync_main_revision_for_space(space)


def other_pages_in(parent: str, without: list[str]) -> list[str]:
	return frappe.get_all(
		"Wiki Document",
		filters={"parent_wiki_document": parent, "name": ["not in", without]},
		order_by="sort_order asc, lft asc",
		pluck="name",
	)


def group_texts(names: list[str]) -> dict[str, str]:
	"""The Overview pages among `names` that hold a group's own text, each with that group. Such a
	page is found by its place in the group, so it cannot leave."""
	section_of = categories.sections_for_wiki_documents(names)
	group_of = dict(
		frappe.get_all(
			"Source Section",
			filters={"name": ["in", list(section_of.values()) or [""]]},
			fields=["name", "wiki_document"],
			as_list=True,
		)
	)
	return {name: group_of[section] for name, section in section_of.items() if group_of[section] != name}


def check_overviews_stay(names: list[str], new_parent: str) -> None:
	for name, group in group_texts(names).items():
		if group != new_parent:
			frappe.throw(
				_("'{0}' holds the text of the group '{1}', so it can only move inside that group.").format(
					*(frappe.db.get_value("Wiki Document", page, "title") for page in (name, group))
				)
			)


def check_move(names: list[str], new_parent: str):
	"""The import whose pages move. Raises when a page cannot go under `new_parent`."""
	imports = editable_imports(names)
	parent_imp = editable_imports([new_parent])[new_parent]
	if not frappe.db.get_value("Wiki Document", new_parent, "is_group"):
		frappe.throw(_("The destination must be a group page."))
	if any(imp.name != parent_imp.name for imp in imports.values()):
		frappe.throw(_("All selected pages must belong to the same wiki."))
	if {new_parent, *get_ancestors_of("Wiki Document", new_parent)} & set(names):
		frappe.throw(_("A page cannot move under itself."))
	check_overviews_stay(names, new_parent)
	return parent_imp


@frappe.whitelist(methods=["POST"])
def bulk_move_pages(wiki_documents: list[str] | str, new_parent: str) -> dict:
	"""Move multiple draft wiki pages under `new_parent` in the same draft wiki."""
	names = list(dict.fromkeys(_as_list(wiki_documents)))
	if not names:
		return {"moved": 0, "titles": []}
	parent_imp = check_move(names, new_parent)

	siblings = other_pages_in(new_parent, names)
	title_of = dict(
		frappe.get_all(
			"Wiki Document",
			filters={"name": ["in", [new_parent, *names]]},
			fields=["name", "title"],
			as_list=True,
		)
	)
	titles = [title_of[name] for name in names]
	place = "to the top level" if is_top_level(new_parent) else f"under '{title_of[new_parent]}'"
	summary = f"Moved {named(titles)} {place}"
	move_draft_pages(names, new_parent, [*siblings, *names])
	_record_bulk_decision(parent_imp, summary)
	_log_bulk_edit(parent_imp, summary, titles=titles)
	return {"moved": len(titles), "titles": titles, "parent_title": title_of[new_parent]}


def check_delete(names: list[str]) -> tuple[dict, list]:
	"""The import of each page, and the pages with the deepest first. Raises when one cannot go."""
	imports_by_page = editable_imports(names)
	if any(is_top_level(name) for name in names):
		frappe.throw(_("The wiki's top level cannot be deleted."))
	selected_set = set(names)

	# Order deepest-first (largest lft first) so leaves are deleted before their parent group.
	rows = frappe.get_all(
		"Wiki Document",
		filters={"name": ["in", names]},
		fields=["name", "title", "is_group", "lft"],
		order_by="lft desc",
	)
	for row in rows:
		if row.is_group:
			children = frappe.get_all(
				"Wiki Document", filters={"parent_wiki_document": row.name}, pluck="name"
			)
			unselected = [child for child in children if child not in selected_set]
			if unselected:
				frappe.throw(
					_("Group '{0}' still holds unselected pages. Select or move them first.").format(
						row.title
					)
				)
	return imports_by_page, rows


@frappe.whitelist(methods=["POST"])
def bulk_delete_pages(wiki_documents: list[str] | str) -> dict:
	"""Delete multiple draft wiki pages (and groups whose children are also selected)."""
	from wiki.api.wiki_space import flush_pending_revision_syncs

	names = list(dict.fromkeys(_as_list(wiki_documents)))
	if not names:
		return {"deleted": 0, "titles": []}
	imports_by_page, rows = check_delete(names)

	titles_by_import: dict[str, list[str]] = {}
	for row in rows:
		titles_by_import.setdefault(imports_by_page[row.name].name, []).append(row.title)
	imports = {imp.name: imp for imp in imports_by_page.values()}

	for row in rows:
		frappe.db.set_value("Source Section", {"wiki_document": row.name}, "wiki_document", None)
		frappe.db.set_value("Wikify Review Decision", {"wiki_document": row.name}, "wiki_document", None)
		frappe.db.set_value(
			"Wikify Review Decision",
			{"target_doctype": "Wiki Document", "target_name": row.name},
			"target_name",
			None,
		)
		frappe.delete_doc("Wiki Document", row.name, ignore_permissions=True)
	for import_name, titles in titles_by_import.items():
		summary = f"Deleted {named(titles)}"
		_record_bulk_decision(imports[import_name], summary)
		_log_bulk_edit(imports[import_name], summary, titles=titles)
	flush_pending_revision_syncs()
	return {"deleted": len(rows), "titles": [row.title for row in rows]}

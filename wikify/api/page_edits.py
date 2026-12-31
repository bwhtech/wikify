"""Changes a person makes to a draft wiki by hand: rename and move one page. No AI runs."""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils.nestedset import get_descendants_of

from wikify.api.permission import can_read_wiki_space
from wikify.api.wiki import (
	check_move,
	editable_imports,
	is_top_level,
	move_draft_pages,
	named,
	other_pages_in,
)
from wikify.engine import store


@frappe.whitelist(methods=["POST"])
def rename(wiki_document: str, title: str) -> dict:
	"""Rename a draft page or group, also in the links that showed its old title. Its address stays."""
	imp = _page_to_edit(wiki_document)
	title = " ".join(title.split())
	if not title:
		frappe.throw(_("A page needs a title."))
	if title == frappe.db.get_value("Wiki Document", wiki_document, "title"):
		return {"title": title, "links_updated": []}
	old, title = store.set_wiki_title(wiki_document, title)
	updated = _relabel_links(imp.wiki_space, wiki_document, old, title)
	summary = f"Renamed '{_short(old)}' to '{_short(title)}'"
	if updated:
		summary += f", also in the links on {named(updated)}"
	_record_edit(imp, summary, wiki_document)
	return {"title": title, "links_updated": updated}


@frappe.whitelist(methods=["POST"])
def move(wiki_document: str, new_parent: str, index: int | None = None) -> dict:
	"""Move a draft page or group to place `index` among the pages of `new_parent`, or to its end."""
	imp = _page_to_edit(wiki_document)
	_assert_page_visible(new_parent)
	check_move([wiki_document], new_parent)
	siblings = other_pages_in(new_parent, [wiki_document])
	siblings.insert(len(siblings) if index is None else max(0, index), wiki_document)
	if siblings == other_pages_in(new_parent, []):
		return {"moved": False}
	page = frappe.db.get_value(
		"Wiki Document", wiki_document, ["title", "parent_wiki_document"], as_dict=True
	)
	move_draft_pages([wiki_document], new_parent, siblings)
	_record_edit(imp, _move_summary(page, new_parent), wiki_document)
	return {"moved": True}


def _page_to_edit(wiki_document: str):
	"""The import of a page the user changes by hand. Raises unless they may change it."""
	_assert_page_visible(wiki_document)
	imp = editable_imports([wiki_document])[wiki_document]
	if is_top_level(wiki_document):
		frappe.throw(_("This is the wiki's top level, not a page."))
	return imp


def _assert_page_visible(wiki_document: str) -> None:
	"""A page of a hidden project gives the same error as a missing page."""
	from wiki.api.wiki_space import _get_wiki_space_for_document

	space = _get_wiki_space_for_document(wiki_document)
	if not space or not can_read_wiki_space(space):
		frappe.throw(_("Wiki page {0} not found.").format(wiki_document), frappe.DoesNotExistError)


def _record_edit(imp, summary: str, wiki_document: str) -> None:
	"""Show a change made by hand in the review's Done list and in the activity timeline."""
	from wikify.jobs._util import log

	store.add_review_decision(
		imp.source_document,
		{
			"id": f"edit:{frappe.generate_hash(length=10)}",
			"code": "edit",
			"title": summary,
			"target": {"doctype": "Wiki Document", "name": wiki_document},
			"fingerprint": "",
		},
		"applied",
		outcome=_("Changed by hand"),
		wiki_document=wiki_document,
	)
	log(
		imp.name,
		"info",
		"review",
		summary,
		meta={"wiki_document": wiki_document},
		event="wiki.edit",
		commit=False,
	)


def _relabel_links(wiki_space: str, wiki_document: str, old: str, new: str) -> list[str]:
	"""Change links that show the page's old title, such as those on Contents. Returns the titles
	of the pages that changed."""
	root_group = frappe.db.get_value("Wiki Space", wiki_space, "root_group")
	route = frappe.db.get_value("Wiki Document", wiki_document, "route")
	pages = frappe.get_all(
		"Wiki Document",
		filters={
			"name": ["in", get_descendants_of("Wiki Document", root_group, ignore_permissions=True)],
			"content": ["like", f"%](/{route}%"],
		},
		fields=["name", "title"],
		order_by="lft asc",
	)
	labels = "|".join(re.escape(label) for label in {old, _link_label(old)})
	link = re.compile(rf"\[(?:{labels})\](?=\(/{re.escape(route)}[)#])")
	updated = []
	for page in pages:
		# Someone can have saved this page after the search above.
		before = frappe.db.get_value("Wiki Document", page.name, "content", for_update=True) or ""
		content = link.sub(lambda _match: f"[{_link_label(new)}]", before)
		if content != before:
			store.set_wiki_content(page.name, content)
			updated.append(page.title)
	return updated


def _link_label(title: str) -> str:
	return re.sub(r"([\\\[\]])", r"\\\1", title)


def _move_summary(page: dict, new_parent: str) -> str:
	title = _short(page.title)
	stays = page.parent_wiki_document == new_parent
	if is_top_level(new_parent):
		return f"Moved '{title}' {'within' if stays else 'to'} the top level"
	group = frappe.db.get_value("Wiki Document", new_parent, "title")
	return f"Moved '{title}' {'within' if stays else 'under'} '{_short(group)}'"


def _short(title: str) -> str:
	"""A review decision keeps 140 characters, which must hold two titles."""
	return title if len(title) <= 40 else f"{title[:39].rstrip()}…"

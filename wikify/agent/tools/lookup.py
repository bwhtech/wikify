from __future__ import annotations

import re

import frappe
from frappe import _

from wikify import categories
from wikify.agent import cards
from wikify.api.permission import assert_readable

SHOWN_VALUES = 30


def find_document(name: str | None) -> str:
	if not name or not frappe.db.exists("Source Document", name):
		frappe.throw(
			_("No document has the id {0}. Pass the document id that current_view shows.").format(name)
		)
	assert_readable(None, name)
	return name


def find_project(project: str | None) -> frappe._dict | None:
	if not project or not frappe.has_permission("Wikify Project", ptype="read"):
		return None
	matched = frappe.get_list(
		"Wikify Project",
		or_filters={"name": project, "project_name": project},
		fields=["name", "project_name"],
		limit=1,
	)
	return matched[0] if matched else None


def find_filter(name: str | None) -> frappe._dict:
	"""The filter with this name or plural name, ignoring case and spaces."""
	filters = frappe.get_all(
		"Wikify Filter",
		fields=["name", "plural_label", "level", "allow_multiple", "set_on_project"],
		order_by="sort_order asc, label asc",
	)
	wanted = categories.normalize(name or "")
	for field in ("name", "plural_label"):
		for row in filters:
			if wanted and categories.normalize(row[field] or "") == wanted:
				row.is_page = row.level == categories.PAGE_LEVEL
				return row
	frappe.throw(
		_("There is no filter called '{0}'. The filters are: {1}.").format(
			name or "", ", ".join(row.name for row in filters) or _("none yet")
		)
	)


def match_value(filter_name: str, token: str) -> frappe._dict | None:
	"""The filter's value with this id or label."""
	name = frappe.db.get_value("Wikify Category", {"name": token, "filter": filter_name})
	name = name or categories.find_value(filter_name, token)
	return name and frappe.db.get_value("Wikify Category", name, ["name", "label"], as_dict=True)


def find_values(filter_name: str, tokens: list[str]) -> list[frappe._dict]:
	"""Every value named by id or label. One that does not exist is an error, so a typo in a label
	never becomes a new value."""
	found = {token: match_value(filter_name, token) for token in tokens}
	if missing := [token for token, value in found.items() if not value]:
		frappe.throw(
			_("{0} has no value called {1}. Its values are: {2}.").format(
				filter_name, quoted(missing), known_labels(filter_name)
			)
		)
	return list({value.name: value for value in found.values()}.values())


def known_labels(filter_name: str) -> str:
	labels = frappe.get_all(
		"Wikify Category", filters={"filter": filter_name}, pluck="label", order_by="label asc"
	)
	more = len(labels) - SHOWN_VALUES
	shown = ", ".join(labels[:SHOWN_VALUES]) or _("none yet")
	return _("{0} and {1} more").format(shown, more) if more > 0 else shown


def as_texts(value: list | str | None) -> list[str]:
	"""A list argument as clean, unique texts. Models sometimes send one text instead of a list."""
	items = [value] if isinstance(value, str) else value or []
	texts = (" ".join(str(item or "").split()) for item in items)
	return list(dict.fromkeys(text for text in texts if text))


def as_document_text(text: str) -> str:
	"""Marks where text from a document starts and ends, so the model can tell it from Wikify's own."""
	inner = re.sub(r"<(\s*/\s*document_text)", r"< \1", text, flags=re.IGNORECASE)
	return f"<document_text>\n{inner}\n</document_text>"


def page_label(name: str) -> str:
	"""A wiki page as a card names it: with its groups and its document, because many pages can have
	the same title, such as the Overview of each group."""
	return " in ".join(page_paths([name])[name])


def page_bullets(rows: list[tuple[str, str]]) -> str:
	"""A line for each wiki page with its note, under the group and the document that hold it."""
	paths = page_paths([page for page, _note in rows])
	places: dict[str, list[str]] = {}
	for page, note in rows:
		title, *place = paths[page]
		places.setdefault(" in ".join(place), []).append(title + note)
	return "\n\n".join(
		_("In {0}:").format(place) + "\n" + cards.bullets(lines) for place, lines in places.items()
	)


def page_paths(names: list[str]) -> dict[str, list[str]]:
	"""The quoted title of each page, of the groups it is in, and of its document."""
	pages: dict[str, frappe._dict] = {}
	wanted = set(names)
	while wanted:
		rows = frappe.get_all(
			"Wiki Document",
			filters={"name": ("in", list(wanted))},
			fields=["name", "title", "parent_wiki_document"],
		)
		pages.update({row.name: row for row in rows})
		wanted = {row.parent_wiki_document for row in rows if row.parent_wiki_document} - pages.keys()
	documents = _documents_by_top_level(list(pages))

	def path(name: str) -> list[str]:
		if name in documents:
			return [cards.quote(documents[name])]
		page = pages[name]
		above = path(page.parent_wiki_document) if page.parent_wiki_document in pages else []
		return [cards.quote(page.title), *above]

	return {name: path(name) for name in names if name in pages}


def _documents_by_top_level(names: list[str]) -> dict[str, str]:
	"""The document's title for each top level in `names`, or the space's name when it has no import."""
	spaces = frappe.get_all(
		"Wiki Space",
		filters={"root_group": ("in", names or [""])},
		fields=["name", "root_group", "space_name"],
	)
	titles = dict(
		frappe.get_all(
			categories.IMPORT,
			filters={"wiki_space": ("in", [space.name for space in spaces] or [""])},
			fields=["wiki_space", "import_title"],
			as_list=True,
		)
	)
	return {space.root_group: titles.get(space.name) or space.space_name for space in spaces}


def quoted(labels: list[str]) -> str:
	return ", ".join(f"'{label}'" for label in labels)

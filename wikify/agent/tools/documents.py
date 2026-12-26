"""Document and project tools: list them with their filter values, and set those values."""

from __future__ import annotations

import frappe
from frappe import _

from wikify import categories
from wikify.agent import cards
from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import as_texts, find_filter, find_project, find_values
from wikify.api import categories as categories_api
from wikify.api.permission import readable_projects

LIST_LIMIT = 100


def describe_values(names: list[str], doctype: str) -> dict[str, str]:
	"""Each document's or project's values as one line, such as `Department: Finance; Campus: North`."""
	only = {"set_on_project": 1} if doctype == categories.PROJECT else {}
	filters = frappe.get_all(
		"Wikify Filter",
		filters={"level": ["!=", categories.PAGE_LEVEL], **only},
		fields=["name", "empty_label"],
		order_by="sort_order asc, label asc",
	)
	labels = dict(frappe.get_all("Wikify Category", fields=["name", "label"], as_list=True))
	held = categories.get_values(names, doctype)

	def shown(name: str, row: dict) -> str:
		values = held.get(name, {}).get(row.name, [])
		return ", ".join(labels[value] for value in values if value in labels) or row.empty_label

	return {name: "; ".join(f"{row.name}: {shown(name, row)}" for row in filters) for name in names}


def _list_projects(tool_args: dict) -> str:
	projects = frappe.get_list(
		"Wikify Project",
		fields=["name", "project_name", "status", "import_count"],
		order_by="project_name asc",
		limit=0,
	)
	if not projects:
		return _("There are no projects you can read.")
	defaults = describe_values([row.name for row in projects], categories.PROJECT)
	lines = [_("{0} project(s), each with the defaults for its new documents:").format(len(projects))]
	for row in projects:
		archived = ", archived" if row.status == "Archived" else ""
		lines.append(
			f"- {row.project_name} `{row.name}` ({row.import_count or 0} documents{archived}). "
			f"{defaults[row.name] or 'No filter sets a default on projects'}"
		)
	return "\n".join(lines)


def _list_documents(tool_args: dict) -> str:
	documents = _matching_documents(tool_args)
	if not documents:
		return _("No documents match.")
	values = describe_values([row.name for row in documents[:LIST_LIMIT]], categories.IMPORT)
	lines = [_("{0} document(s):").format(len(documents))]
	for row in documents[:LIST_LIMIT]:
		lines.append(
			f"- {row.import_title} `{row.source_document or row.name}` "
			f"({_project_label(row)}, {row.status}). {values[row.name]}"
		)
	if len(documents) > LIST_LIMIT:
		lines.append(
			_("{0} more are not listed. Pass a project or a filter to narrow the list.").format(
				len(documents) - LIST_LIMIT
			)
		)
	return "\n".join(lines)


def _matching_documents(tool_args: dict) -> list[frappe._dict]:
	projects = [_project(tool_args).name] if tool_args.get("project") else readable_projects()
	documents = frappe.get_list(
		categories.IMPORT,
		filters={"project": ["in", projects or [""]]},
		fields=["name", "import_title", "source_document", "project", "project_name", "status"],
		order_by="project_name asc, import_title asc",
		limit=0,
	)
	if tool_args.get("missing_filter"):
		holders = _holders(find_filter(tool_args["missing_filter"]).name)
		return [row for row in documents if row.name not in holders]
	if tool_args.get("filter") or tool_args.get("value"):
		filter_name = find_filter(tool_args.get("filter")).name
		tokens = as_texts(tool_args.get("value"))
		if not tokens:
			frappe.throw(_("Pass `value` with `filter`, or use `missing_filter`."))
		holders = _holders(filter_name, find_values(filter_name, tokens)[0].name)
		return [row for row in documents if row.name in holders]
	return documents


def _holders(filter_name: str, value: str | None = None) -> set[str]:
	link = {"parenttype": categories.IMPORT, "filter": filter_name}
	if value:
		link["category"] = value
	return set(frappe.get_all("Wikify Category Link", filters=link, pluck="parent"))


def _project(tool_args: dict) -> frappe._dict:
	project = find_project(tool_args.get("project"))
	if not project:
		frappe.throw(_("Project '{0}' not found. Use list_projects.").format(tool_args.get("project")))
	return project


def _edit_document_values(tool_args: dict) -> str:
	from wikify.jobs._util import log

	titles = {row.name: f"{row.import_title} ({_project_label(row)})" for row in _imports(tool_args)}
	said, changed = _edit_values(categories.IMPORT, titles, tool_args)
	# Logs commits, so it waits until every document is saved.
	filter_name = find_filter(tool_args.get("filter")).name
	for name, values in changed.items():
		log(name, "info", "assistant", f"Set {filter_name} to {values}", event="assistant")
	return said


def _document_values_card(tool_args: dict) -> str:
	titles = {
		row.name: _("{0} in the project {1}").format(
			cards.quote(row.import_title), cards.quote(row.project_name or row.project)
		)
		for row in _imports(tool_args)
	}
	return _values_card(categories.IMPORT, titles, tool_args)


def _imports(tool_args: dict) -> list[frappe._dict]:
	ids = as_texts(tool_args.get("documents"))
	if not ids:
		frappe.throw(_("Provide at least one document id in `documents`."))
	return [_import_of(token) for token in ids]


def _import_of(token: str) -> frappe._dict:
	"""A document's id is its Source Document, or its import until the PDF is read."""
	fields = ["name", "import_title", "project", "project_name"]
	found = frappe.db.get_value(categories.IMPORT, {"source_document": token}, fields, as_dict=True)
	found = found or frappe.db.get_value(categories.IMPORT, token, fields, as_dict=True)
	if not found:
		frappe.throw(_("No document has the id {0}. Use list_documents.").format(token))
	return found


def _project_label(row: frappe._dict) -> str:
	return f"project {row.project_name or row.project} `{row.project}`"


def _edit_project_defaults(tool_args: dict) -> str:
	project = _project(tool_args)
	saved, _changed = _edit_values(categories.PROJECT, {project.name: project.project_name}, tool_args)
	return saved + "\n" + _("New documents start with these values. Existing documents stay the same.")


def _project_defaults_card(tool_args: dict) -> str:
	project = _project(tool_args)
	titles = {project.name: _("The project {0}").format(cards.quote(project.project_name))}
	card = _values_card(categories.PROJECT, titles, tool_args)
	return card + "\n" + _("Only new documents start with these values.")


def _checked_edits(doctype: str, holders: dict[str, str], tool_args: dict) -> tuple[str, dict]:
	"""The filter and the value ids to add, remove or replace."""
	filter_name = find_filter(tool_args.get("filter")).name
	edits = {
		key: [value.name for value in find_values(filter_name, as_texts(tool_args[key]))]
		for key in ("add", "remove", "replace")
		if tool_args.get(key) is not None
	}
	if not edits:
		frappe.throw(_("Provide `add`, `remove` or `replace`."))
	if "replace" in edits and len(edits) > 1:
		frappe.throw(_("Pass `replace` alone, or `add` and `remove`."))
	for name in holders:
		categories_api.get_holder(doctype, name, "write")
	return filter_name, edits


def _values_card(doctype: str, holders: dict[str, str], tool_args: dict) -> str:
	filter_name, edits = _checked_edits(doctype, holders, tool_args)
	before = categories.get_values(list(holders), doctype)
	changed = categories.changed_values(list(holders), filter_name, doctype, **edits)
	labels = _value_labels(filter_name)
	if not changed:
		frappe.throw(_("Nothing changed: {0} already has these values there.").format(filter_name))

	def change(name: str, values: list[str]) -> str:
		now = before.get(name, {}).get(filter_name, [])
		return f"{holders[name]}: {_shown(now, labels)} → {_shown(values, labels)}"

	return "\n\n".join(
		[
			_("Change {0} in {1} place(s):").format(cards.quote(filter_name), len(changed)),
			cards.bullets([change(name, values) for name, values in changed.items()]),
			_("Done has no Undo for this."),
		]
	)


def _edit_values(doctype: str, holders: dict[str, str], tool_args: dict) -> tuple[str, dict[str, str]]:
	"""What the model reads, and the new values of each holder that changed."""
	filter_name, edits = _checked_edits(doctype, holders, tool_args)
	before = _labels(filter_name, list(holders), doctype)
	changed = categories.bulk_edit_values(list(holders), filter_name, doctype, **edits)
	after = _labels(filter_name, list(holders), doctype)
	lines = [_("Changed {0} on {1} of {2}:").format(filter_name, len(changed), len(holders))]
	for name, title in holders.items():
		lines.append(
			f"- {title}: {before[name]} → {after[name]}"
			if name in changed
			else f"- {title}: {after[name]} (no change)"
		)
	return "\n".join(lines), {name: after[name] for name in changed}


def _labels(filter_name: str, names: list[str], doctype: str) -> dict[str, str]:
	labels, held = _value_labels(filter_name), categories.get_values(names, doctype)
	return {name: _shown(held.get(name, {}).get(filter_name, []), labels) for name in names}


def _value_labels(filter_name: str) -> dict[str, str]:
	return dict(
		frappe.get_all(
			"Wikify Category", filters={"filter": filter_name}, fields=["name", "label"], as_list=True
		)
	)


def _shown(values: list[str], labels: dict[str, str]) -> str:
	return ", ".join(labels[value] for value in values) or _("no value")


VALUE_EDITS = {
	"filter": {"type": "string", "description": "The filter's name, such as Department or Campus."},
	"add": {
		"type": "array",
		"items": {"type": "string"},
		"description": "Value names or ids to add. On a filter that takes one value, it replaces the old one.",
	},
	"remove": {
		"type": "array",
		"items": {"type": "string"},
		"description": "Value names or ids to take off.",
	},
	"replace": {
		"type": "array",
		"items": {"type": "string"},
		"description": "Set exactly these values instead. Pass [] to clear the filter.",
	},
}

TOOLS = [
	Tool(
		name="list_projects",
		description="List the projects with their ids, document counts and filter defaults.",
		parameters={"type": "object", "properties": {}},
		handler=_list_projects,
	),
	Tool(
		name="list_documents",
		description=(  # nosemgrep
			"List documents with their ids, status and filter values, such as Department and Document "
			"type. Narrow it by project, by one value, or to documents where a filter is not set."
		),
		parameters={
			"type": "object",
			"properties": {
				"project": {"type": "string", "description": "A project's id or name."},
				"filter": {"type": "string", "description": "With `value`: the filter to match on."},
				"value": {
					"type": "string",
					"description": "Only documents that hold this value of `filter`.",
				},
				"missing_filter": {
					"type": "string",
					"description": "Only documents that have no value for this filter.",
				},
			},
		},
		handler=_list_documents,
	),
	Tool(
		name="edit_document_values",
		description=(  # nosemgrep
			"Set a filter's values on one or many documents: their department, campus, category, document "
			"type or any other document filter. The values must exist. Tags go on pages instead, with "
			"edit_page_tags."
		),
		parameters={
			"type": "object",
			"properties": {
				"documents": {
					"type": "array",
					"items": {"type": "string"},
					"description": "Document ids from current_view or list_documents.",
				},
				**VALUE_EDITS,
			},
			"required": ["documents", "filter"],
		},
		handler=_edit_document_values,
		card=_document_values_card,
		mutates=True,
	),
	Tool(
		name="edit_project_defaults",
		description=(  # nosemgrep
			"Set the values that new documents in a project start with. It does not change the documents "
			"already there. Works only for filters with set_on_project on."
		),
		parameters={
			"type": "object",
			"properties": {
				"project": {"type": "string", "description": "The project's id or name."},
				**VALUE_EDITS,
			},
			"required": ["project", "filter"],
		},
		handler=_edit_project_defaults,
		card=_project_defaults_card,
		mutates=True,
	),
]

"""Filter tools: the filters (Department, Campus, Tags) and the values each one offers."""

from __future__ import annotations

import frappe
from frappe import _

from wikify import categories
from wikify.agent import cards
from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import as_texts, find_filter, find_values, match_value, quoted
from wikify.api import categories as categories_api
from wikify.roles import only_for_managers

# Tailwind builds only the icon classes the frontend names, so another icon would not show.
ICONS = [
	"lucide-building-2",
	"lucide-map-pin",
	"lucide-tag",
	"lucide-tags",
	"lucide-file-text",
	"lucide-book-open",
	"lucide-users",
	"lucide-graduation-cap",
	"lucide-briefcase",
	"lucide-calendar",
	"lucide-globe",
	"lucide-shield",
	"lucide-layers",
]
FLAGS = {
	"allow_multiple": "A document or page may hold more than one value.",
	"show_in_list": "Show it as a column in the Home list.",
	"show_in_numbers": "Show a count at the top of Home.",
	"empty_means_all": "A document with no value matches every value, as an empty Campus means all campuses.",
	"set_on_project": "A project can hold a default that its new documents start with. Not for page filters.",
}
SETTINGS = {
	"description": {"type": "string", "description": "One sentence on what the filter is for."},
	"plural_label": {"type": "string", "description": "Plural name, such as Departments."},
	"empty_label": {
		"type": "string",
		"description": "What to show when there is no value. Default 'Not set'.",
	},
	"icon": {"type": "string", "enum": ICONS},
	**{flag: {"type": "boolean", "description": text} for flag, text in FLAGS.items()},
}
FILTER_ARG = {"type": "string", "description": "The filter's name, such as Department, Campus or Tags."}


def _list_filters(tool_args: dict) -> str:
	only = tool_args.get("filter") and find_filter(tool_args["filter"]).name
	filters = [row for row in categories_api.get_filters() if not only or row.name == only]
	if not filters:
		return _("There are no filters yet.")
	counts = _counts()
	return "\n\n".join(_describe_filter(row, counts) for row in filters)


def _describe_filter(row: dict, counts: dict[str, dict[str, int]]) -> str:
	values = [f"- {value.label} `{value.name}` ({_usage(value.name, counts)})" for value in row["values"]]
	return "\n".join([_describe_settings(row), *(values or [_("(no values yet)")])])


def _counts() -> dict[str, dict[str, int]]:
	return {
		"document": categories_api.document_counts(),
		"page": categories_api.section_counts(),
		"project default": categories_api.document_counts(categories.PROJECT),
	}


def _usage(value: str, counts: dict[str, dict[str, int]]) -> str:
	used = [(by_value[value], unit) for unit, by_value in counts.items() if by_value.get(value)]
	return ", ".join(f"{count} {unit}{'' if count == 1 else 's'}" for count, unit in used) or "not used"


def _describe_settings(row: dict) -> str:
	holder = "page" if row["level"] == categories.PAGE_LEVEL else "document"
	how_many = "one or more values" if row["allow_multiple"] else "one value"
	settings = [f"{flag}: {'on' if row[flag] else 'off'}" for flag in FLAGS if flag != "allow_multiple"]
	return "\n".join(
		[
			f"## {row['name']}: {how_many} per {holder}",
			*([row["description"]] if row["description"] else []),
			f"Settings: {', '.join(settings)}, empty_label: '{row['empty_label']}', icon: {row['icon']}",
		]
	)


def _settings_from(tool_args: dict) -> dict:
	settings = {key: tool_args[key] for key in SETTINGS if tool_args.get(key) is not None}
	return {key: int(bool(value)) if key in FLAGS else value for key, value in settings.items()}


def _saved_settings(name: str) -> str:
	return _describe_settings(next(row for row in categories_api.get_filters() if row.name == name))


def _new_label(tool_args: dict, key: str) -> str:
	label = next(iter(as_texts(tool_args.get(key))), "")
	if not label:
		frappe.throw(_("Provide a non-empty `{0}`.").format(key))
	return label


def _create_filter(tool_args: dict) -> str:
	values = _new_filter(tool_args)
	name = categories_api.save_filter(values=values)
	created = _("Created the filter.") + "\n" + _saved_settings(name)
	return f"{created}\n{_add_values(name, tool_args)}" if as_texts(tool_args.get("values")) else created


def _create_filter_card(tool_args: dict) -> str:
	filter_values = _new_filter(tool_args)
	holder = _("wiki pages") if filter_values["level"] == categories.PAGE_LEVEL else _("documents")
	values = as_texts(tool_args.get("values"))
	lines = [
		_("Create the filter {0} for {1}.").format(cards.quote(filter_values["label"]), holder),
		_("Its values: {0}").format(cards.quote_all(values)) if values else "",
		cards.bullets(
			[f"{_setting(key)}: {_state(key, value)}" for key, value in _settings_from(tool_args).items()]
		),
	]
	return "\n\n".join(line for line in lines if line)


def _new_filter(tool_args: dict) -> dict:
	label, level = _new_label(tool_args, "label"), tool_args.get("level") or categories.DOCUMENT_LEVEL
	if level not in (categories.DOCUMENT_LEVEL, categories.PAGE_LEVEL):
		frappe.throw(
			_("`level` must be {0} or {1}.").format(categories.DOCUMENT_LEVEL, categories.PAGE_LEVEL)
		)
	_assert_free(label)
	settings = _settings_from(tool_args)
	_assert_fits_level(settings, level)
	return {**settings, "label": label, "level": level}


def _assert_free(label: str) -> None:
	if existing := frappe.db.get_value("Wikify Filter", label):
		frappe.throw(_("The filter '{0}' already exists.").format(existing))


def _assert_fits_level(settings: dict, level: str) -> None:
	if level == categories.PAGE_LEVEL and settings.get("set_on_project"):
		frappe.throw(_("A filter for wiki pages cannot be set on a project."))


def _setting(key: str) -> str:
	return frappe.get_meta("Wikify Filter").get_label(key)


def _state(key: str, value: str | int | None) -> str:
	if key in FLAGS:
		return _("on") if value else _("off")
	return cards.quote(value)


def _edit_filter(tool_args: dict) -> str:
	name, settings = _filter_edit(tool_args)
	return _("Saved the filter.") + "\n" + _saved_settings(categories_api.save_filter(name, settings))


def _edit_filter_card(tool_args: dict) -> str:
	name, settings = _filter_edit(tool_args)
	now = frappe.db.get_value("Wikify Filter", name, list(settings), as_dict=True)
	changes = [
		f"{_setting(key)}: {_state(key, now[key])} → {_state(key, value)}" for key, value in settings.items()
	]
	return "\n\n".join([_("Change the filter {0}:").format(cards.quote(name)), cards.bullets(changes)])


def _filter_edit(tool_args: dict) -> tuple[str, dict]:
	name = find_filter(tool_args.get("filter")).name
	settings = _settings_from(tool_args)
	doc = frappe.get_doc("Wikify Filter", name)
	if tool_args.get("new_label"):
		settings["label"] = _new_label(tool_args, "new_label")
		if settings["label"].casefold() != name.casefold():
			_assert_free(settings["label"])
	if not settings:
		frappe.throw(_("Provide at least one setting to change."))
	_assert_fits_level(settings, doc.level)
	if doc.allow_multiple and settings.get("allow_multiple") == 0:
		doc.check_single_values()
	return name, settings


def _delete_filter(tool_args: dict) -> str:
	name = _filter_to_delete(tool_args)
	categories_api.delete_filter(name)
	return _("Deleted the filter {0}.").format(name)


def _filter_to_delete(tool_args: dict) -> str:
	name = find_filter(tool_args.get("filter")).name
	if count := frappe.db.count("Wikify Category", {"filter": name}):
		frappe.throw(
			_("{0} still has {1} value(s). Delete or merge them first, if the user wants that.").format(
				name, count
			)
		)
	return name


def _create_filter_values(tool_args: dict) -> str:
	return _add_values(find_filter(tool_args.get("filter")).name, tool_args)


def _create_values_card(tool_args: dict) -> str:
	filter_name, labels = find_filter(tool_args.get("filter")).name, as_texts(tool_args.get("values"))
	if not labels:
		frappe.throw(_("Provide at least one value in `values`."))
	new = [label for label in labels if not categories.find_value(filter_name, label)]
	if not new:
		frappe.throw(_("{0} already has {1}.").format(filter_name, quoted(labels)))
	return _("Add to the filter {0}: {1}. No document or page changes.").format(
		cards.quote(filter_name), cards.quote_all(new)
	)


def _add_values(filter_name: str, tool_args: dict) -> str:
	only_for_managers()
	labels = as_texts(tool_args.get("values"))
	if not labels:
		frappe.throw(_("Provide at least one value in `values`."))
	lines = []
	for label in labels:
		name, created = categories.ensure_value(filter_name, label)
		stored = frappe.db.get_value("Wikify Category", name, "label")
		text = _("Created '{0}' `{1}` in {2}.") if created else _("'{0}' `{1}` is already in {2}.")
		lines.append(text.format(stored, name, filter_name))
	return "\n".join(lines)


def _rename_filter_value(tool_args: dict) -> str:
	filter_name, value, label = _value_rename(tool_args)
	renamed = categories_api.rename(value.name, label)
	return _("Renamed '{0}' to '{1}' in {2}.").format(renamed["old_label"], renamed["label"], filter_name)


def _rename_value_card(tool_args: dict) -> str:
	filter_name, value, label = _value_rename(tool_args)
	return _("Rename {0} to {1} in {2}, everywhere it is used.").format(
		_with_usage([value]), cards.quote(label), filter_name
	)


def _value_rename(tool_args: dict) -> tuple[str, frappe._dict, str]:
	filter_name, value = _one_value(tool_args)
	label = _new_label(tool_args, "new_label")
	other = categories.find_value(filter_name, label, exclude=value.name)
	if other:
		frappe.throw(
			_("{0} already has '{1}'. Use merge_filter_values to merge '{2}' into it.").format(
				filter_name, frappe.db.get_value("Wikify Category", other, "label"), value.label
			)
		)
	return filter_name, value, label


def _one_value(tool_args: dict) -> tuple[str, frappe._dict]:
	filter_name = find_filter(tool_args.get("filter")).name
	return filter_name, find_values(filter_name, [_new_label(tool_args, "value")])[0]


def _merge_filter_values(tool_args: dict) -> str:
	only_for_managers()
	filter_name, sources, target = _merge_plan(tool_args)
	into = target.name or categories.ensure_value(filter_name, target.label)[0]
	merged = categories_api.merge_many([source.name for source in sources], into)
	return _("Merged {0} into '{1}' in {2}. {3} place(s) that used them now use '{1}'.").format(
		quoted(merged["merged_labels"]), merged["target_label"], filter_name, merged["moved_links"]
	)


def _merge_plan(tool_args: dict) -> tuple[str, list[frappe._dict], frappe._dict]:
	"""The filter, the values that go, and the one that stays, which has no name when it is new."""
	filter_name = find_filter(tool_args.get("filter")).name
	into = _new_label(tool_args, "into")
	target = match_value(filter_name, into) or frappe._dict(name=None, label=into)
	sources = find_values(filter_name, as_texts(tool_args.get("sources")))
	sources = [source for source in sources if source.name != target.name]
	if not sources:
		frappe.throw(_("Nothing to merge. Name at least one other value in `sources`."))
	return filter_name, sources, target


def _merge_card(tool_args: dict) -> str:
	filter_name, sources, target = _merge_plan(tool_args)
	into = cards.quote(target.label)
	new = "" if target.name else " " + _("{0} is new.").format(into)
	return _(
		"Merge {0} into {1} in {2}.{3} Documents, pages and project defaults move to {1}, and the "
		"merged values are deleted. This cannot be undone."
	).format(_with_usage(sources), into, filter_name, new)


def _delete_filter_value(tool_args: dict) -> str:
	filter_name, value = _one_value(tool_args)
	removed = categories_api.remove(value.name)
	return _("Deleted '{0}' from {1}. It was taken off {2} place(s).").format(
		removed["label"], filter_name, removed["removed_links"]
	)


def _delete_value_card(tool_args: dict) -> str:
	filter_name, value = _one_value(tool_args)
	return _(
		"Delete {0} from {1} and take it off everything that uses it. No document or page is deleted. "
		"This cannot be undone."
	).format(_with_usage([value]), filter_name)


def _delete_filter_card(tool_args: dict) -> str:
	return _("Delete the filter {0}. It has no values, so no document or page changes.").format(
		_filter_to_delete(tool_args)
	)


def _with_usage(values: list[frappe._dict]) -> str:
	counts = _counts()
	return ", ".join(f"{cards.quote(value.label)} ({_usage(value.name, counts)})" for value in values)


def _parameters(required: list[str], **properties: dict) -> dict:
	return {"type": "object", "properties": properties, "required": required}


def _text(description: str) -> dict:
	return {"type": "string", "description": description}


def _texts(description: str) -> dict:
	return {"type": "array", "items": {"type": "string"}, "description": description}


TOOLS = [
	Tool(
		name="list_filters",
		description=(  # nosemgrep
			"List the filters, such as Department, Campus, Category, Document type and Tags: each one's "
			"settings, its values with their ids, and how many documents, pages and projects use each value."
		),
		parameters=_parameters([], filter=_text("Only this filter.")),
		handler=_list_filters,
	),
	Tool(
		name="create_filter",
		description=(  # nosemgrep
			"Create a filter, with its values if the user names them. To add a value to a filter that "
			"exists, use create_filter_values."
		),
		parameters=_parameters(
			["label"],
			label=_text("The filter's name, singular, such as Audience."),
			level={
				"type": "string",
				"enum": [categories.DOCUMENT_LEVEL, categories.PAGE_LEVEL],
				"description": "Whether documents (default) or wiki pages hold its values. It cannot change later.",
			},
			values=_texts("The values it starts with."),
			**SETTINGS,
		),
		handler=_create_filter,
		card=_create_filter_card,
		mutates=True,
	),
	Tool(
		name="edit_filter",
		description="Rename a filter or change its settings. Pass only what changes.",
		parameters=_parameters(["filter"], filter=FILTER_ARG, new_label=_text("Its new name."), **SETTINGS),
		handler=_edit_filter,
		card=_edit_filter_card,
		mutates=True,
	),
	Tool(
		name="delete_filter",
		description="Delete a filter that has no values.",
		parameters=_parameters(["filter"], filter=FILTER_ARG),
		handler=_delete_filter,
		card=_delete_filter_card,
		mutates=True,
	),
	Tool(
		name="create_filter_values",
		description=(  # nosemgrep
			"Add values to a filter: a new department, campus, category, document type or tag. This does "
			"not set them on any document or page."
		),
		parameters=_parameters(
			["filter", "values"], filter=FILTER_ARG, values=_texts("The names of the new values.")
		),
		handler=_create_filter_values,
		card=_create_values_card,
		mutates=True,
	),
	Tool(
		name="rename_filter_value",
		description="Rename one value of a filter everywhere it is used.",
		parameters=_parameters(
			["filter", "value", "new_label"],
			filter=FILTER_ARG,
			value=_text("The value's current name or id."),
			new_label=_text("Its new name."),
		),
		handler=_rename_filter_value,
		card=_rename_value_card,
		mutates=True,
	),
	Tool(
		name="merge_filter_values",
		description=(  # nosemgrep
			"Merge values of one filter that mean the same. Everything that uses `sources` moves to "
			"`into`, and the sources are deleted. `into` may be a new name."
		),
		parameters=_parameters(
			["filter", "sources", "into"],
			filter=FILTER_ARG,
			sources=_texts("Names or ids of the values to merge away."),
			into=_text("Name or id of the value to keep, or a new name."),
		),
		handler=_merge_filter_values,
		card=_merge_card,
		mutates=True,
	),
	Tool(
		name="delete_filter_value",
		description=(  # nosemgrep
			"Delete one value of a filter and take it off everything that uses it. "
			"To replace it with another value, use merge_filter_values."
		),
		parameters=_parameters(
			["filter", "value"], filter=FILTER_ARG, value=_text("The value's name or id.")
		),
		handler=_delete_filter_value,
		card=_delete_value_card,
		mutates=True,
	),
]

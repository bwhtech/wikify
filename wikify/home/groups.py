"""The groups Home filters and rolls up by: project, document and each Wikify Filter."""

from __future__ import annotations

from collections import Counter

import frappe

from wikify.categories import DOCUMENT_LEVEL, PAGE_LEVEL

PROJECT = "project"
DOCUMENT = "document"
PAGES = "pages"
STRUCTURAL_KEYS = (PROJECT, DOCUMENT)


def build_groups(imports: list[dict]) -> list[dict]:
	projects = {imp.project: imp.project_name or imp.project for imp in imports}
	documents = {imp.name: imp.import_title or imp.name for imp in imports}
	groups = [
		{
			"key": PROJECT,
			"label": "Project",
			"plural_label": "Projects",
			"icon": "lucide-folder",
			"level": DOCUMENT_LEVEL,
			"kind": "hierarchy",
			"filter": PROJECT,
			"labels": projects,
		},
		{
			"key": DOCUMENT,
			"label": "Document",
			"plural_label": "Documents",
			"icon": "lucide-file-text",
			"level": DOCUMENT_LEVEL,
			"kind": "hierarchy",
			"filter": DOCUMENT,
			"labels": documents,
		},
	]
	values = frappe.get_all("Wikify Category", fields=["name", "label", "filter"])
	for row in frappe.get_all(
		"Wikify Filter",
		fields=[
			"name",
			"label",
			"plural_label",
			"icon",
			"level",
			"show_in_list",
			"show_in_numbers",
			"empty_label",
			"empty_means_all",
		],
		order_by="sort_order asc, label asc",
	):
		groups.append(
			{
				**row,
				"level": row.level or DOCUMENT_LEVEL,
				"kind": "filter",
				"key": frappe.scrub(row.name),
				"plural_label": row.plural_label or f"{row.label}s",
				"filter": row.name,
				"labels": {value.name: value.label for value in values if value.filter == row.name},
			}
		)
	return groups


def parse_selection(filters: dict, groups: list[dict]) -> dict[str, set[str]]:
	"""{filter: picked values}, keeping only known groups and values."""
	selection = {}
	for group in groups:
		picked = filters.get(group["key"]) or []
		picked = {picked} if isinstance(picked, str) else set(picked)
		if picked := picked & set(group["labels"]):
			selection[group["filter"]] = picked
	return selection


def matches(page: dict, selection: dict[str, set[str]], skip: str | None = None) -> bool:
	return all(
		picked & set(page.match_values[filter_name])
		for filter_name, picked in selection.items()
		if filter_name != skip
	)


def add_options(group: dict, pages: list[dict], selection: dict) -> None:
	"""Each option's count is the pages that would match with only that value picked in
	this group and every other group unchanged."""
	counts = Counter()
	for page in pages:
		if matches(page, selection, skip=group["filter"]):
			for value in page.match_values[group["filter"]]:
				counts[value] += 1
	options = [
		{"name": name, "label": label, "count": counts[name]} for name, label in group["labels"].items()
	]
	group["options"] = sorted(options, key=lambda option: (-option["count"], option["label"].casefold()))
	group["selected"] = sorted(selection.get(group["filter"], []))


def add_group_variance(groups: list[dict], matching: list[dict]) -> None:
	for group in groups:
		texts = {_group_display_text(page, group) for page in matching}
		group["has_values"] = any(texts)
		group["varies"] = len(texts) > 1


def _group_display_text(page: dict, group: dict) -> str:
	if group["key"] == PROJECT:
		return page.imp.project or ""
	if group["key"] == DOCUMENT:
		return page.imp.name or ""
	labels = [group["labels"][v] for v in page["values"].get(group["filter"], [])]
	if labels:
		return ", ".join(labels)
	return (group.get("empty_label") or "") if group.get("empty_means_all") else ""


def resolve_by(
	requested_by: str | None,
	matching: list[dict],
	selection: dict[str, set[str]],
	groups: list[dict],
	search: str,
) -> tuple[str, str]:
	valid_keys = {group["key"] for group in groups} | {PAGES}
	req = (requested_by or "").strip()
	if req and req != "auto" and req in valid_keys:
		return req, "manual"

	if search:
		return PAGES, "search"

	if not selection:
		return PROJECT, "default"

	page_level_filters = {group["filter"] for group in groups if group.get("level") == PAGE_LEVEL}
	if any(filter_name in page_level_filters for filter_name in selection):
		return PAGES, "page_filter"

	if not matching:
		return PAGES, "empty"

	matching_docs = {page.imp.name for page in matching}
	if len(selection.get(DOCUMENT, set())) == 1 or len(matching_docs) == 1:
		return PAGES, "single_document"

	matching_projects = {page.imp.project for page in matching}
	if len(selection.get(PROJECT, set())) == 1 or len(matching_projects) == 1:
		return DOCUMENT, "single_project"

	return PROJECT, "filtered_projects"

from __future__ import annotations

from collections import Counter
from html import unescape

import frappe
from frappe.utils import cint, md_to_html, strip_html_tags

from wikify.categories import DOCUMENT_LEVEL, PAGE_LEVEL, SECTION, get_values

PROJECT = "project"
DOCUMENT = "document"
PAGES = "pages"
STRUCTURAL_KEYS = (PROJECT, DOCUMENT)
MAX_LIMIT = 100
PUBLISHED_PAGES = """select page.name, page.title, page.route, page.parent_wiki_document,
	page.modified, sd.name as source
	from `tabSource Document` sd
	join `tabWiki Document` root on root.name = sd.wiki_root_group
	join `tabWiki Document` page on page.lft > root.lft and page.rgt < root.rgt
	where sd.name in %(sources)s and page.is_group = 0 and page.is_published = 1
	order by page.modified desc, page.name asc"""


@frappe.whitelist()
def get_home(
	filters: dict | str | None = None,
	search: str | None = None,
	start: int = 0,
	limit: int = 50,
	by: str | None = None,
) -> dict:
	search = (search or "").strip()
	imports, pages, project_descriptions = readable_pages()
	groups = build_groups(imports)
	attach_page_values(pages, imports, groups)
	searched = [page for page in pages if matches_search(page.title, search)] if search else pages
	selection = parse_selection(frappe.parse_json(filters) or {}, groups)
	matching = [page for page in searched if matches(page, selection)]
	for group in groups:
		add_options(group, searched, selection)
	add_group_variance(groups, matching)

	resolved_by, auto_reason = resolve_by(by, matching, selection, groups, search)
	start_i = max(cint(start), 0)
	limit_i = min(cint(limit), MAX_LIMIT)

	if by is None or resolved_by == PAGES:
		page_list, pages_has_more = page_rows(matching, groups, start_i, limit_i)
	else:
		page_list, pages_has_more = [], False

	if resolved_by != PAGES:
		rollup_rows, rows_has_more, rows_total = build_rollup_rows(
			matching, resolved_by, groups, project_descriptions, start_i, limit_i
		)
	else:
		rollup_rows, rows_has_more, rows_total = [], False, len(matching)

	public_groups = [
		{key: group[key] for key in group if key not in ("filter", "labels")} for group in groups
	]
	facets = build_facets(groups, pages, matching, selection)

	return {
		"pages": page_list,
		"has_more": pages_has_more,
		"rows": rollup_rows,
		"rows_has_more": rows_has_more,
		"rows_total": rows_total,
		"resolved_by": resolved_by,
		"auto_reason": auto_reason,
		"facets": facets,
		"numbers": build_numbers(groups, imports, pages, matching),
		"groups": public_groups,
	}


def readable_pages() -> tuple[list[dict], list[dict], dict[str, str]]:
	imports = frappe.get_list(
		"Wikify Import",
		filters={"status": "Published", "source_document": ["is", "set"]},
		fields=["name", "import_title", "project", "project_name", "source_document"],
		order_by="name asc",
		limit_page_length=0,
	)
	sources = [imp.source_document for imp in imports]
	if not sources:
		return [], [], {}
	pages = frappe.db.sql(PUBLISHED_PAGES, {"sources": tuple(sources)}, as_dict=True)
	if not pages:
		return [], [], {}
	by_source = {imp.source_document: imp for imp in imports}
	active_sources = {page.source for page in pages}
	imports = [imp for imp in imports if imp.source_document in active_sources]
	values = get_values([imp.name for imp in imports])
	for imp in imports:
		imp["values"] = {
			**values.get(imp.name, {}),
			PROJECT: [imp.project],
			DOCUMENT: [imp.name],
		}
	for page in pages:
		page.imp = by_source[page.source]

	project_names = list({imp.project for imp in imports if imp.project})
	descriptions = (
		dict(
			frappe.get_all(
				"Wikify Project",
				filters={"name": ["in", project_names]},
				fields=["name", "description"],
				as_list=True,
			)
		)
		if project_names
		else {}
	)
	return imports, pages, {name: (desc or "").strip() for name, desc in descriptions.items()}


def attach_page_values(pages: list[dict], imports: list[dict], groups: list[dict]) -> None:
	"""Attach document-level values (from the import) and page-level values (from the
	Source Section), plus `match_values` honoring `empty_means_all`."""
	if not pages:
		return
	page_filters = {group["filter"] for group in groups if group.get("level") == PAGE_LEVEL}
	section_values: dict[str, dict[str, list[str]]] = {}
	by_page: dict[str, str] = {}
	if page_filters:
		by_page = section_by_page([imp.source_document for imp in imports], pages)
		if by_page:
			section_values = get_values(list(set(by_page.values())), SECTION)

	for page in pages:
		page.section = by_page.get(page.name)
		sec_vals = section_values.get(page.section or "", {})
		combined = {
			**page.imp["values"],
			**{filter_name: sec_vals.get(filter_name, []) for filter_name in page_filters},
		}
		page["values"] = {
			group["filter"]: [
				value for value in combined.get(group["filter"], []) if value in group["labels"]
			]
			for group in groups
		}
		page.match_values = {
			group["filter"]: page["values"][group["filter"]]
			or (list(group["labels"]) if group.get("empty_means_all") else [])
			for group in groups
		}


def section_by_page(sources: list[str], pages: list[dict]) -> dict[str, str]:
	"""Map each published Wiki Document name to the Source Section whose text it shows."""
	sections = frappe.get_all(
		SECTION,
		filters={"source_document": ["in", sources]},
		fields=["name", "wiki_document", "is_group"],
	)
	leaf_by_wiki: dict[str, str] = {}
	group_by_wiki: dict[str, str] = {}
	for section in sections:
		if not section.wiki_document:
			continue
		if section.is_group:
			group_by_wiki[section.wiki_document] = section.name
		else:
			leaf_by_wiki[section.wiki_document] = section.name
	mapping: dict[str, str] = {}
	for page in pages:
		if section_name := leaf_by_wiki.get(page.name):
			mapping[page.name] = section_name
		elif (
			page.parent_wiki_document
			and (group_section := group_by_wiki.get(page.parent_wiki_document))
			and (page.route or "").endswith(f"-{group_section}")
		):
			mapping[page.name] = group_section
	return mapping


def matches_search(title: str | None, search: str) -> bool:
	return search.casefold() in (title or "").casefold()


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


def _group_display_text(page: dict, group: dict) -> str:
	if group["key"] == PROJECT:
		return page.imp.project or ""
	if group["key"] == DOCUMENT:
		return page.imp.name or ""
	labels = [group["labels"][v] for v in page["values"].get(group["filter"], [])]
	if labels:
		return ", ".join(labels)
	return (group.get("empty_label") or "") if group.get("empty_means_all") else ""


def add_group_variance(groups: list[dict], matching: list[dict]) -> None:
	for group in groups:
		texts = {_group_display_text(page, group) for page in matching}
		group["has_values"] = any(texts)
		group["varies"] = len(texts) > 1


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


def build_facets(
	groups: list[dict],
	all_pages: list[dict],
	matching: list[dict],
	selection: dict[str, set[str]],
) -> list[dict]:
	facets: list[dict] = []
	by_key = {group["key"]: group for group in groups}

	def _distinct_tally(page_list: list[dict], group: dict) -> Counter:
		tally = Counter()
		filter_name = group["filter"]
		for page in page_list:
			for value in page.match_values.get(filter_name, []):
				tally[value] += 1
		return tally

	def _facet_entry(group: dict) -> dict:
		filter_name = group["filter"]
		matched_tally = _distinct_tally(matching, group)
		total_tally = _distinct_tally(all_pages, group)
		top_values = [
			group["labels"][val]
			for val, _cnt in sorted(
				matched_tally.items(), key=lambda item: (-item[1], group["labels"][item[0]].casefold())
			)
		]
		selected_names = sorted(selection.get(filter_name, []))
		selected_items = [{"name": name, "label": group["labels"][name]} for name in selected_names]
		return {
			"key": group["key"],
			"label": group["label"],
			"plural_label": group["plural_label"],
			"icon": group.get("icon") or "lucide-tag",
			"level": group.get("level") or DOCUMENT_LEVEL,
			"kind": group.get("kind") or "filter",
			"filterable": True,
			"value": len(matched_tally),
			"total": len(total_tally),
			"selected": selected_items,
			"preview": top_values[:2],
			"preview_more": max(len(top_values) - 2, 0),
			"options": group["options"],
		}

	facets.append(_facet_entry(by_key[PROJECT]))
	facets.append(_facet_entry(by_key[DOCUMENT]))

	latest_modified = max((page.modified for page in matching if page.modified), default=None)
	facets.append(
		{
			"key": PAGES,
			"label": "Page",
			"plural_label": "Pages",
			"icon": "lucide-book-open",
			"level": PAGE_LEVEL,
			"kind": "hierarchy",
			"filterable": False,
			"value": len(matching),
			"total": len(all_pages),
			"selected": [],
			"latest_modified": latest_modified,
			"preview": [],
			"preview_more": 0,
			"options": [],
		}
	)

	for group in groups:
		if group["key"] in STRUCTURAL_KEYS:
			continue
		facets.append(_facet_entry(group))

	return facets


def _accumulate_rollup_buckets(
	matching: list[dict],
	resolved_by: str,
	target: dict,
	filter_groups: list[dict],
	page_groups: list[dict],
) -> dict[str, dict]:
	target_filter = target["filter"]
	buckets: dict[str, dict] = {}
	for page in matching:
		for val in page.match_values.get(target_filter, []):
			bucket = buckets.setdefault(
				val,
				{
					"name": val,
					"label": target["labels"].get(val, val),
					"projects": {},
					"documents": set(),
					"page_count": 0,
					"modified": page.modified,
					"group_tallies": {g["key"]: Counter() for g in filter_groups},
					"tag_tally": Counter(),
					"tag_labels": {},
				},
			)
			_add_page_to_bucket(bucket, page, val, resolved_by, filter_groups, page_groups)
	return buckets


def _add_page_to_bucket(
	bucket: dict,
	page: dict,
	val: str,
	resolved_by: str,
	filter_groups: list[dict],
	page_groups: list[dict],
) -> None:
	imp = page.imp
	bucket["projects"][imp.project] = imp.project_name or imp.project
	bucket["documents"].add(imp.name)
	bucket["page_count"] += 1
	if page.modified and (not bucket["modified"] or page.modified > bucket["modified"]):
		bucket["modified"] = page.modified
	for g in filter_groups:
		for gv in page["values"].get(g["filter"], []):
			bucket["group_tallies"][g["key"]][gv] += 1
	for pg in page_groups:
		for tv in page["values"].get(pg["filter"], []):
			if resolved_by == pg["key"] and tv == val:
				continue
			bucket["tag_tally"][tv] += 1
			bucket["tag_labels"][tv] = pg["labels"][tv]


def _rollup_subtitle(
	resolved_by: str, val: str, project_names: list[str], project_descriptions: dict[str, str]
) -> str:
	if resolved_by == PROJECT:
		return project_descriptions.get(val, "")
	if resolved_by == DOCUMENT:
		return project_names[0] if project_names else ""
	if len(project_names) <= 2:
		return ", ".join(project_names)
	return f"{', '.join(project_names[:2])} +{len(project_names) - 2}"


def _format_rollup_row(
	bucket: dict,
	resolved_by: str,
	filter_groups: list[dict],
	project_descriptions: dict[str, str],
) -> dict:
	val = bucket["name"]
	project_names = sorted(bucket["projects"].values(), key=str.casefold)
	row_values = {
		g["key"]: [
			{"name": v, "label": g["labels"][v], "count": cnt}
			for v, cnt in sorted(
				bucket["group_tallies"][g["key"]].items(),
				key=lambda item: (-item[1], g["labels"][item[0]].casefold()),
			)
		]
		for g in filter_groups
		if g["key"] != resolved_by
	}
	top_tags = [
		{"name": tv, "label": bucket["tag_labels"][tv], "count": cnt}
		for tv, cnt in sorted(
			bucket["tag_tally"].items(),
			key=lambda item: (-item[1], bucket["tag_labels"][item[0]].casefold()),
		)
	]
	return {
		"name": val,
		"label": bucket["label"],
		"subtitle": _rollup_subtitle(resolved_by, val, project_names, project_descriptions),
		"filter_key": resolved_by,
		"project_count": len(bucket["projects"]),
		"document_count": len(bucket["documents"]),
		"page_count": bucket["page_count"],
		"modified": bucket["modified"],
		"values": row_values,
		"tags": top_tags,
		"tag_count": len(top_tags),
	}


def build_rollup_rows(
	matching: list[dict],
	resolved_by: str,
	groups: list[dict],
	project_descriptions: dict[str, str],
	start: int,
	limit: int,
) -> tuple[list[dict], bool, int]:
	target = next((group for group in groups if group["key"] == resolved_by), None)
	if not target or not matching:
		return [], False, 0

	filter_groups = [group for group in groups if group["key"] not in STRUCTURAL_KEYS]
	page_groups = [group for group in filter_groups if group.get("level") == PAGE_LEVEL]
	buckets = _accumulate_rollup_buckets(matching, resolved_by, target, filter_groups, page_groups)
	all_rows = [
		_format_rollup_row(bucket, resolved_by, filter_groups, project_descriptions)
		for bucket in buckets.values()
	]
	all_rows.sort(key=lambda row: (-row["page_count"], row["label"].casefold()))
	total = len(all_rows)
	if limit < 1:
		return [], False, total
	window = all_rows[start : start + limit]
	has_more = total > start + limit
	return window, has_more, total


def build_numbers(
	groups: list[dict], imports: list[dict], pages: list[dict], matching: list[dict]
) -> list[dict]:
	documents = Counter()
	for page in matching:
		documents[page.imp.import_title] += 1
	matching_imports = {page.imp.name for page in matching}
	numbers = [
		number("pages", "Pages", len(matching), len(pages)),
		number("documents", "Documents", len(matching_imports), len(imports), documents),
	]
	for group in groups:
		if group["key"] == DOCUMENT:
			continue
		if group["key"] != PROJECT and not group.get("show_in_numbers"):
			continue
		tally = Counter()
		for page in matching:
			for value in page["values"].get(group["filter"], []):
				tally[group["labels"][value]] += 1
		numbers.append(number(group["key"], group["plural_label"], len(tally), len(group["labels"]), tally))
	return numbers


def number(key: str, label: str, value: int, total: int, tally: Counter | None = None) -> dict:
	top = tally.most_common(1) if tally else []
	return {
		"key": key,
		"label": label,
		"value": value,
		"total": total,
		"top": {"label": top[0][0], "count": top[0][1]} if top else None,
	}


def page_rows(matching: list[dict], groups: list[dict], start: int, limit: int) -> tuple[list[dict], bool]:
	start = max(start, 0)
	if not matching or limit < 1:
		return [], False
	window = matching[start : start + limit]
	has_more = len(matching) > start + limit
	if not window:
		return [], False
	contents = dict(
		frappe.get_all(
			"Wiki Document",
			filters={"name": ["in", [row.name for row in window]]},
			fields=["name", "content"],
			as_list=True,
		)
	)
	filter_groups = [group for group in groups if group["key"] not in STRUCTURAL_KEYS]
	can_write_import = {
		imp_name: _can_write_import(imp_name) for imp_name in {row.imp.name for row in window}
	}
	pages = []
	for row in window:
		imp = row.imp
		section = getattr(row, "section", None)
		pages.append(
			{
				"name": row.name,
				"title": row.title,
				"route": row.route,
				"modified": row.modified,
				"section": section,
				"can_write": bool(section and can_write_import.get(imp.name)),
				"excerpt": excerpt(contents.get(row.name)),
				"import": {"name": imp.name, "title": imp.import_title, "project": imp.project},
				"values": {
					group["key"]: [
						{"name": value, "label": group["labels"][value]}
						for value in row["values"].get(group["filter"], [])
					]
					for group in filter_groups
				},
			}
		)
	return pages, has_more


def _can_write_import(import_name: str) -> bool:
	return bool(frappe.has_permission("Wikify Import", "write", doc=import_name))


def excerpt(markdown: str | None) -> str:
	text = unescape(strip_html_tags(md_to_html((markdown or "")[:1000]) or ""))
	return " ".join(text.split())[:200]

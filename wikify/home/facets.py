"""The filter bar and the number strip above the list."""

from __future__ import annotations

from collections import Counter

from wikify.categories import DOCUMENT_LEVEL, PAGE_LEVEL
from wikify.home.groups import DOCUMENT, PAGES, PROJECT, STRUCTURAL_KEYS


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

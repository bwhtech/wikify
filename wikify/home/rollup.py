"""One row per project, document or filter value, with the pages under it counted."""

from __future__ import annotations

from collections import Counter

from wikify.categories import PAGE_LEVEL
from wikify.home.groups import DOCUMENT, PROJECT, STRUCTURAL_KEYS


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

"""Where on its PDF page a review spot sits: the tables or figures the issue is about,
as boxes in fractions of the page, so the PDF pane can outline them."""

from __future__ import annotations

import fitz

from wikify.engine import images


def for_issue(pdf_path: str | None, issue: dict) -> list[dict]:
	kind = region_kind(issue)
	page_no = issue["target"].get("page_no")
	if not (kind and pdf_path and page_no) or issue["target"]["doctype"] != "Source Page":
		return []
	with fitz.open(pdf_path) as document:
		if page_no > document.page_count:
			return []
		page = document[page_no - 1]
		boxes = table_boxes(page) if kind == "Table" else figure_boxes(page, images.repeated_images(document))
		width, height = page.rect.width, page.rect.height
	return [
		{"label": kind, "box": [box[0] / width, box[1] / height, box[2] / width, box[3] / height]}
		for box in boxes
	]


def region_kind(issue: dict) -> str | None:
	if issue["category"] == "tables":
		return "Table"
	if issue["category"] == "visuals" or "picture" in issue["title"].lower():
		return "Figure"
	return None


def table_boxes(page) -> list[tuple]:
	return [tuple(table.bbox) for table in page.find_tables().tables]


def figure_boxes(page, repeated: set[bytes]) -> list[tuple]:
	return [figure.bbox for figure in images.find_figures(page, repeated)]

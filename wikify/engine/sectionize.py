"""Sectionize pass (Slice 4) — build a doc's Source Section tree from its pages.

Ported from the POC `pipeline._store_sections`: take each page's canonical markdown,
strip cross-page boilerplate (running headers/footers that would read as fake
headings), split into hierarchical sections honoring the embedded PDF outline, and
rebuild the `Source Section` NestedSet tree.

Run at the end of both parse (canonical == baseline there) and remediate (canonical ==
adopted output), so the tree always reflects the best available markdown — the
remediate rebuild never reverts to empty/pre-cleanup text.

0.3 Slice 18 adds the **incremental** path: `rebuild_section_markdown` re-derives one
section's markdown from its pages' canonical without touching the tree, so a page-scoped
re-parse can propagate to the section the wiki preview renders.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import frappe
from frappe import _

from wikify import categories
from wikify.engine import images, llm, store
from wikify.engine.lint import repair_markdown
from wikify.engine.loader.cleanup import clean_pages, document_boilerplate
from wikify.engine.loader.page_plan import plan_pages
from wikify.engine.loader.sectionizer import _HEADING_RE, _clean_title, sectionize
from wikify.engine.loader.toc import toc_level_map
from wikify.engine.tagging import partition_sections, tag_document
from wikify.errors import AiStoppedError, ReadableError, reader_message


def sectionize_document(source_document: str, pdf_path: str, project_context: str = "") -> int:
	"""Rebuild the Source Section tree from the doc's canonical pages. Returns the count."""
	level_map = toc_level_map(str(pdf_path))
	page_texts = images.text_layers(pdf_path)
	pages = clean_pages(
		images.drop_figure_echoes(store.get_canonical_pages(source_document), page_texts), page_texts
	)
	sections = sectionize(pages, level_map)
	if not sections:
		message = _("No text was found in this PDF.")
		if not llm.has_openrouter():
			message += " " + _(
				"If its pages are scans, a Wikify Admin must set the OpenRouter key in Wikify Settings. "
				"Then try again."
			)
		raise ReadableError(message)
	sections = plan_pages(
		sections,
		project_context,
		use_llm=llm.has_openrouter() and not frappe.flags.in_test,
	)
	# 0.6 auto-fix boundary: mechanical markdown repairs in the assembled section
	# product, pre-review. Page canonical stays untouched — pages are evidence.
	for sec in sections:
		sec.markdown = repair_markdown(sec.markdown)
	return store.replace_sections(source_document, sections)


def rebuild_sections(
	source_document: str,
	pdf_path: str,
	stage_cb: Callable[[str], None] | None = None,
	project_context: str = "",
	event_cb: Callable[[str, dict], None] | None = None,
) -> int:
	"""Rebuild the section tree and assign page-level Tags when a model key is available.
	Returns the section count. Shared tail of the parse and remediate passes.
	`event_cb(event, meta)` reports `sections.done` and `tags.*` for the log."""
	if stage_cb:
		stage_cb("Building section tree")
	count = sectionize_document(source_document, pdf_path, project_context)
	if event_cb:
		event_cb("sections.done", {"sections": count, "top_level": store.count_top_sections(source_document)})
	if count and not frappe.flags.in_test and categories.page_tag_filter():
		if llm.has_openrouter():
			tag_document_sections(source_document, count, stage_cb, project_context, event_cb)
		elif event_cb:
			event_cb("tags.skipped", {"reason": "no_model"})
	return count


def _tagging_counts(source_document: str, count: int, skip_tagged: bool) -> tuple[int, int]:
	filter_name = categories.page_tag_filter()
	if not (skip_tagged and filter_name):
		return count, 0
	pending, cached = partition_sections(source_document, filter_name)
	return len(pending), cached


def tag_document_sections(
	source_document: str,
	count: int,
	stage_cb: Callable[[str], None] | None,
	project_context: str,
	event_cb: Callable[[str, dict], None] | None,
	skip_tagged: bool = False,
) -> None:
	emit = event_cb or (lambda *_args: None)
	report = stage_cb or (lambda _label: None)
	pending_count, cached = _tagging_counts(source_document, count, skip_tagged)
	if skip_tagged and not pending_count:
		emit("tags.cached", {"sections": cached})
		return

	report("Tagging sections")
	meta = {"sections": pending_count}
	if cached:
		meta.update({"cached": cached, "total": cached + pending_count})
	emit("tags.start", meta)

	def progress_cb(done: int, total: int, _title: str, _labels: list[str]) -> None:
		report(f"Tagging sections ({cached + done}/{cached + total})")
		emit("tags.progress", {"done": done, "total": total})

	try:
		extra = {"skip_tagged": True} if skip_tagged else {}
		result = tag_document(
			source_document,
			progress_cb=progress_cb,
			project_context=project_context,
			**extra,
		)
	except AiStoppedError:
		raise
	except Exception as error:
		if type(error).__name__ == "SupersededRunError":
			raise
		frappe.log_error(title="Wikify section tagging failed")
		emit("tags.error", {"error": reader_message(error)})
		return
	emit("tags.done", result)


_tag_sections = tag_document_sections


# --- 0.3 Slice 18: incremental page → section propagation ------------------------------


def sections_covering_page(source_document: str, page_no: int) -> list[dict]:
	"""The deepest Source Sections whose page range covers `page_no`.

	Ancestor groups span their children's ranges, so a page is "covered" by its whole
	ancestry; only the deepest covering nodes (no covering descendant of their own) are
	candidates for propagation. One result = unambiguous owner; several = the page is a
	boundary page shared between sections.
	"""
	rows = frappe.get_all(
		"Source Section",
		filters={
			"source_document": source_document,
			"page_start": ["<=", page_no],
			"page_end": [">=", page_no],
		},
		fields=["name", "title", "page_start", "page_end", "lft", "rgt"],
		order_by="lft asc",
	)
	return [r for r in rows if not any(o.lft > r.lft and o.rgt < r.rgt for o in rows)]


def overlapping_sections(section_name: str) -> list[dict]:
	"""Non-ancestor, non-descendant sections whose page range intersects this one's.

	These are the neighbors that share a boundary page — a whole-page-range rebuild of
	this section would also absorb content that belongs to them.
	"""
	sec = frappe.db.get_value(
		"Source Section",
		section_name,
		["source_document", "page_start", "page_end", "lft", "rgt"],
		as_dict=True,
	)
	if not sec or not (sec.page_start and sec.page_end):
		return []
	rows = frappe.get_all(
		"Source Section",
		filters={
			"source_document": sec.source_document,
			"name": ["!=", section_name],
			"page_start": ["<=", sec.page_end],
			"page_end": [">=", sec.page_start],
		},
		fields=["name", "title", "page_start", "page_end", "lft", "rgt"],
		order_by="lft asc",
	)
	return [
		r
		for r in rows
		if not (r.lft < sec.lft and r.rgt > sec.rgt)  # ancestor
		and not (r.lft > sec.lft and r.rgt < sec.rgt)  # descendant
	]


def ancestor_titles(sec: dict) -> list[str]:
	return frappe.get_all(
		"Source Section",
		filters={
			"source_document": sec.source_document,
			"lft": ["<", sec.lft],
			"rgt": [">", sec.rgt],
		},
		pluck="title",
	)


def drop_leading_headings(markdown: str, titles: list[str]) -> str:
	"""Remove the headings at the top that only repeat the page's title or a parent group's.
	The PDF prints them there, but the wiki shows them in the page title and the tree."""
	repeated = {_title_key(title) for title in titles}
	while True:
		first_line, _, body = markdown.partition("\n")
		heading = _HEADING_RE.match(first_line)
		if not heading or _title_key(_clean_title(heading.group(2))) not in repeated:
			return markdown
		markdown = body.strip()


def _title_key(title: str) -> tuple[str, ...]:
	return tuple(re.findall(r"\w+", title.casefold()))


def rebuild_section_markdown(
	section_name: str, dry_run: bool = False, overrides: dict[int, str] | None = None
) -> dict:
	"""Re-derive ONE section's markdown from its pages' canonical, tree untouched.

	Adopts the whole `page_start`-`page_end` canonical slice (boilerplate-stripped, same
	`clean_pages` pass full sectionize uses). Boundary pages shared with neighboring
	sections are reported in `overlaps` — the caller decides whether whole-page adoption
	is acceptable or a surgical `edit_section_content` is the better fix.
	"""
	sec = frappe.db.get_value(
		"Source Section",
		section_name,
		["source_document", "title", "page_start", "page_end", "lft", "rgt"],
		as_dict=True,
	)
	if not sec:
		raise ValueError(f"Section {section_name} not found.")
	if not (sec.page_start and sec.page_end):
		raise ValueError(f"Section '{sec.title}' has no page range to rebuild from.")

	document_pages = [
		(n, (overrides or {}).get(n, md)) for n, md in store.get_canonical_pages(sec.source_document)
	]
	pages = [(n, md) for n, md in document_pages if sec.page_start <= n <= sec.page_end]
	if not pages:
		raise ValueError(f"No pages found in range {sec.page_start}-{sec.page_end}.")

	cleaned = clean_pages(pages, boilerplate=document_boilerplate(document_pages))
	markdown = repair_markdown("\n\n".join(md.strip() for _, md in cleaned if md.strip()))
	markdown = drop_leading_headings(markdown, [sec.title, *ancestor_titles(sec)])
	if dry_run:
		return {"section": section_name, "markdown": markdown}
	overlaps = overlapping_sections(section_name)
	store.set_section_markdown(section_name, markdown)
	return {
		"section": section_name,
		"title": sec.title,
		"chars": len(markdown),
		"pages": (sec.page_start, sec.page_end),
		"overlaps": [{"name": o.name, "title": o.title} for o in overlaps],
	}

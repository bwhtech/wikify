"""Wikify pipeline package — ported from the POC (`scratch/pdf_lab/`).

No Flask, no SQLite: persistence goes through `store.py` (the Frappe ORM seam).
The POC logic is preserved; only the I/O boundaries change.

`parse_pdf` is the headless entry point: render + baseline-parse every page of a PDF
into Source Document + Source Page rows, **score each page** (deterministic always;
LLM judge for visual / opted-in pages), and mirror the mean composite onto the doc.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import fitz  # PyMuPDF
import frappe

from wikify.engine import images, llm, pdf_utils, settings, spend, store
from wikify.engine.finalize import finalize_document
from wikify.engine.generate import generate_wiki
from wikify.engine.parsers import pymupdf as baseline
from wikify.engine.remediate import remediate_pdf
from wikify.engine.reparse import reparse_page
from wikify.engine.sectionize import rebuild_sections, sectionize_document
from wikify.engine.tagging import tag_document
from wikify.engine.verify import score_page
from wikify.rag import events

__all__ = [
	"finalize_document",
	"generate_wiki",
	"parse_pdf",
	"remediate_pdf",
	"reparse_page",
	"sectionize_document",
	"tag_document",
]


def is_page_parsed(page: dict) -> bool:
	return bool(page.get("image") and (page.get("canonical_source") or page.get("verdict")))


def parse_pdf(
	pdf_path: str,
	title: str | None = None,
	import_name: str | None = None,
	pdf_url: str | None = None,
	project: str | None = None,
	project_context: str = "",
	progress_cb: Callable[[int, int], None] | None = None,
	page_cb: Callable[..., None] | None = None,
	stage_cb: Callable[[str], None] | None = None,
	sectionize: bool = True,
	source_document: str | None = None,
	on_document: Callable[[str], None] | None = None,
) -> str:
	pdf_path = str(pdf_path)
	title = title or Path(pdf_path).stem

	# Resolve tunables once (visual classification + whether to judge text pages).
	min_chars = int(settings.get("visual_min_chars"))
	min_drawings = int(settings.get("visual_min_drawings"))
	dpi = int(settings.get("render_dpi"))
	judge_all = bool(settings.get("judge_all_pages"))

	composites: list[float] = []

	with fitz.open(pdf_path) as doc:
		total = doc.page_count
		sd, reusing = _resolve_document(
			source_document,
			title=title,
			import_name=import_name,
			pdf_url=pdf_url,
			project=project,
			on_document=on_document,
		)
		complete = _load_complete_pages(sd, total) if reusing else {}
		done_count = len(complete)
		repeated = images.repeated_images(doc) if done_count < total else {}

		for i, page in enumerate(doc):
			page_no = i + 1
			if page_no in complete:
				if complete[page_no].get("composite") is not None:
					composites.append(complete[page_no]["composite"])
				continue

			score, kind, metrics = _parse_single_page(
				sd,
				pdf_path,
				page,
				page_no,
				repeated,
				dpi=dpi,
				min_chars=min_chars,
				min_drawings=min_drawings,
				judge_all=judge_all,
			)
			composites.append(score.composite)
			done_count += 1

			if page_cb:
				page_cb(page_no, total, kind, score, metrics)
			if progress_cb:
				progress_cb(done_count, total)
		mean = round(sum(composites) / len(composites), 3) if composites else None
		store.set_page_count(sd, total)
		store.set_mean_score(sd, mean)
		if not any(p.get("remediation_method") for p in complete.values()):
			store.set_canonical_mean(sd, mean)

	# Build the section tree over the (baseline == canonical at parse time) markdown.
	# Skipped when the caller will remediate first (remediation rebuilds over the cleaned
	# canonical markdown), so the tree is built once, not twice.
	if sectionize:
		llm.reset_metrics()
		rebuild_sections(sd, pdf_path, stage_cb, project_context=project_context)
		store.add_document_cost(sd, store.cost_of(llm.get_metrics()))
	return sd


def _resolve_document(
	source_document: str | None,
	*,
	title: str,
	import_name: str | None,
	pdf_url: str | None,
	project: str | None,
	on_document: Callable[[str], None] | None,
) -> tuple[str, bool]:
	if source_document and frappe.db.exists("Source Document", source_document):
		return source_document, True
	sd = store.create_document(
		title=title,
		import_name=import_name,
		pdf_url=pdf_url,
		parser=baseline.NAME,
		project=project,
	)
	if on_document:
		on_document(sd)
	return sd, False


def _parse_single_page(
	sd: str,
	pdf_path: str,
	page,
	page_no: int,
	repeated: dict[bytes, int],
	*,
	dpi: int,
	min_chars: int,
	min_drawings: int,
	judge_all: bool,
):
	png = pdf_utils.render_png(page, dpi=dpi)
	kind = pdf_utils.classify_page(page, min_chars, min_drawings)
	use_judge = judge_all or kind == "visual"
	if use_judge:
		spend.assert_allowed()
	page_text = page.get_text("text")
	markdown = baseline.parse_page(pdf_path, page_no, page_text)
	page_name = store.add_page(sd, page_no, kind, png, markdown)
	figures = images.page_figures(page, repeated, page_name, page_no)
	if figures:
		markdown = images.place_figures(markdown, figures, page_no)
		store.set_baseline_markdown(page_name, markdown)

	image_data_url = pdf_utils.png_to_data_url(png) if use_judge else None
	llm.reset_metrics()
	score = score_page(
		page_no,
		markdown,
		page_text,
		image_data_url=image_data_url,
		use_judge=use_judge,
		page_kind=kind,
	)
	store.set_page_scores(page_name, score)
	with events.suspended_indexing():
		store.set_canonical(page_name, markdown, score.composite, "baseline")
	metrics = llm.get_metrics()
	page_cost = store.add_page_cost(page_name, metrics)
	store.add_document_cost(sd, page_cost)
	return score, kind, metrics


def _load_complete_pages(source_document: str, total: int) -> dict[int, dict]:
	complete: dict[int, dict] = {}
	for row in store.get_page_states(source_document):
		page_no = row["page_no"]
		if 1 <= page_no <= total and is_page_parsed(row) and page_no not in complete:
			complete[page_no] = row
		else:
			store.delete_page(row["name"])
	return complete

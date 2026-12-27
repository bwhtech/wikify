from __future__ import annotations

import fitz

from wikify.engine import diagrams, images, llm, pdf_utils, regions, remediate, settings, spend, store
from wikify.engine.loader.cleanup_llm import clean_markdown
from wikify.engine.parsers import vlm
from wikify.engine.verify import score_page
from wikify.errors import KeyRejectedError, ReadableError, note_failure


def _page_row(source_document: str, page_no: int) -> dict:
	page = store.get_page(source_document, page_no)
	if not page:
		raise ReadableError(f"Page {page_no} of {source_document} not found.")
	return page


def reparse_page(
	source_document: str,
	pdf_path: str,
	page_no: int,
	method: str | None = None,
	instruction: str = "",
	project_context: str = "",
	adopt: bool = True,
) -> dict:
	"""Re-read one page. With `adopt=False` the result is kept apart as a preview, so a
	person sees it before it replaces the canonical text."""
	if not llm.has_openrouter():
		raise ReadableError("OpenRouter key not set — re-parsing needs cloud models.")
	spend.assert_allowed()

	page = _page_row(source_document, page_no)
	judge_all = bool(settings.get("judge_all_pages"))
	dpi = int(settings.get("render_dpi"))
	base_md = page["baseline_markdown"] or ""

	with fitz.open(str(pdf_path)) as doc:
		fpage = doc[page_no - 1]
		gt = fpage.get_text("text")
		shape_hint = regions.shape_hint(regions.find_regions(fpage))
		figures = images.page_figures(fpage, images.repeated_images(doc), page["name"], page_no)
		data_url = pdf_utils.png_to_data_url(pdf_utils.render_png(fpage, dpi=dpi))

	kind = page["kind"]
	if method not in ("cleanup", "vlm"):
		method = "vlm"
	use_judge = judge_all or kind == "visual"
	img = data_url if use_judge else None

	llm.reset_metrics()
	new_md = (
		vlm.parse_page_image(
			data_url,
			project_context=project_context,
			instruction=instruction,
			shape_hint=shape_hint,
			figure_hint=images.figure_hint(figures),
		)
		if method == "vlm"
		else clean_markdown(base_md, project_context=project_context, instruction=instruction)
	)
	new_md = images.place_figures(new_md, figures, page_no)
	page_image = store.get_page_image(page["name"]) or ""
	new_md, diagram_notes = diagrams.remove_unverified_diagrams(new_md, page_image)
	new_md = remediate.finish_images(new_md, page_image)
	try:
		new_ps = score_page(page_no, new_md, gt, image_data_url=img, use_judge=use_judge, page_kind=kind)
	except KeyRejectedError as error:
		# The read is paid for, so it is kept without a judge score.
		new_ps = score_page(page_no, new_md, gt, page_kind=kind)
		new_ps.notes.append(f"judge failed: {note_failure(error)}")
	notes = "; ".join([*new_ps.notes, *diagram_notes]) or None

	if adopt:
		store.set_remediation(page["name"], method, new_md, new_ps, adopted=True, notes=notes)
		store.set_canonical(page["name"], new_md, new_ps.composite, method)
		recompute_canonical_mean(source_document)
	else:
		store.set_page_preview(page["name"], new_md, new_ps.composite, notes, instruction)
	store.add_document_cost(source_document, store.add_page_cost(page["name"], llm.get_metrics()))

	return {
		"page_no": page_no,
		"method": method,
		"composite": new_ps.composite,
		"verdict": new_ps.verdict,
		"chars": len(new_md),
		"markdown": new_md,
	}


def recompute_canonical_mean(source_document: str) -> None:
	rows = store.get_canonical_composites(source_document)
	comps = [c for c in rows if c is not None]
	store.set_canonical_mean(source_document, round(sum(comps) / len(comps), 3) if comps else None)

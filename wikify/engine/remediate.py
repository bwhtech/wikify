from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

import fitz
import frappe

from wikify.engine import diagrams, images, llm, pdf_utils, regions, settings, spend, store
from wikify.engine.loader.cleanup_llm import clean_markdown
from wikify.engine.parsers import vlm
from wikify.engine.sectionize import rebuild_sections
from wikify.engine.verify import PageScore, score_page
from wikify.engine.verify import deterministic as det
from wikify.errors import KeyRejectedError, ReadableError, note_failure
from wikify.rag import events

ADOPTION_COMPOSITE_RATIO = 0.9
MIN_CANONICAL_CHARS = 40
# Every page that is being read is still paid for after a spending stop.
MAX_WORKERS = 16
_IMAGE_EMBED_RE = re.compile(rf"{images.IMAGE_PATTERN}|{images.HTML_IMAGE_PATTERN}", re.IGNORECASE)
_MARKUP_RE = re.compile(r"[\s#*_>|`~\-]+")


def content_chars(markdown: str) -> int:
	return len(_MARKUP_RE.sub("", _IMAGE_EMBED_RE.sub("", markdown or "")))


def finish_images(markdown: str, page_image: str) -> str:
	"""Leave only image links that work. A page that is one image shows the scan of the page."""
	markdown = markdown or ""
	is_one_image = content_chars(markdown) < MIN_CANONICAL_CHARS
	finished = images.drop_unhosted_images(markdown)
	if not (page_image and is_one_image) or _IMAGE_EMBED_RE.search(finished):
		return finished
	return f"{finished}\n\n![Source page]({page_image})".strip()


def best_composite(candidates: list[tuple], baseline_composite: float) -> float:
	return max([baseline_composite or 0.0, *(candidate[2].composite for candidate in candidates)])


def pick_winner(candidates: list[tuple], baseline_composite: float, baseline_markdown: str) -> tuple | None:
	best = best_composite(candidates, baseline_composite)
	best_chars = max([content_chars(baseline_markdown), *(content_chars(c[1]) for c in candidates)])
	eligible = [
		c
		for c in candidates
		if c[3]
		and c[2].composite >= best * ADOPTION_COMPOSITE_RATIO
		and (content_chars(c[1]) >= MIN_CANONICAL_CHARS or content_chars(c[1]) >= best_chars)
	]
	vlm_candidate = next((c for c in eligible if c[0] == "vlm"), None)
	cleanup_candidate = next((c for c in eligible if c[0] == "cleanup"), None)
	if vlm_candidate and (
		not cleanup_candidate or vlm_candidate[2].composite >= cleanup_candidate[2].composite
	):
		return vlm_candidate
	return cleanup_candidate


def is_target(page: dict, scope: str) -> bool:
	if scope == "none":
		return False
	if scope == "all":
		return True
	if scope == "pending":
		return not page.get("remediation_method") or is_target(page, "failed")
	if scope == "failed":
		return "vlm failed:" in (page["remediation_notes"] or "") and page["canonical_source"] in (
			None,
			"",
			"baseline",
		)
	return page["verdict"] != "pass"


def paid_read(page: dict) -> str:
	"""A vision read that was stored without a score, because the key was rejected before the judge."""
	is_unjudged = page.get("remediation_method") == "vlm" and is_target(page, "failed")
	return (page.get("remediation_markdown") or "") if is_unjudged else ""


def read_page(
	site: str, data_url: str, base_md: str, with_cleanup: bool, paid_md: str, **hints: str
) -> tuple[dict, list[dict]]:
	"""A page's VLM read and cleanup, run on a pool thread with its own site context."""
	frappe.init(site, force=True)
	frappe.connect()
	try:
		llm.reset_metrics()
		reads = {"vlm": paid_md or attempt(vlm.parse_page_image, data_url, **hints)}
		if with_cleanup and not isinstance(reads["vlm"], KeyRejectedError):
			reads["cleanup"] = attempt(
				clean_markdown,
				base_md,
				project_context=hints["project_context"],
				instruction=hints["instruction"],
			)
		return reads, llm.get_metrics()
	finally:
		frappe.destroy()


def attempt(function: Callable, *args, **kwargs):
	try:
		return function(*args, **kwargs)
	except Exception as error:
		return error


def outcome(read):
	if isinstance(read, Exception):
		raise read
	return read


def as_completed_within(jobs: Iterable[tuple[tuple, Future]], depth: int) -> Iterator[tuple]:
	"""Yield `(context, future.result())` as jobs finish, keeping `depth` jobs in flight."""
	contexts: dict[Future, tuple] = {}
	for context, future in jobs:
		contexts[future] = context
		if len(contexts) > depth:
			yield pop_finished(contexts)
	while contexts:
		yield pop_finished(contexts)


def pop_finished(contexts: dict[Future, tuple]) -> tuple:
	"""The earliest submitted of the finished jobs, so pages stay close to reading order."""
	finished, _ = wait(contexts, return_when=FIRST_COMPLETED)
	future = next(future for future in contexts if future in finished)
	return contexts.pop(future), future.result()


def _needs_canonical_sync(page: dict) -> bool:
	source = page.get("canonical_source")
	if not source:
		return True
	return bool(
		page.get("remediation_adopted")
		and source == "baseline"
		and page.get("remediation_method")
		and page.get("remediation_markdown")
	)


def _sync_non_target_canonical(
	pages: list[dict],
	target_names: set[str],
	doc: fitz.Document,
	repeated: dict[bytes, int],
	canon_md: dict[int, str],
	canon_comp: dict[int, float | None],
	canon_src: dict[int, str],
) -> None:
	stale = [p for p in pages if p["name"] not in target_names and _needs_canonical_sync(p)]
	if not stale:
		return
	with events.suspended_indexing():
		for p in stale:
			pno = p["page_no"]
			page_image = p.get("image") or ""
			figures = images.page_figures(doc[pno - 1], repeated, p["name"], pno)
			if p.get("remediation_adopted") and p.get("remediation_method") and p.get("remediation_markdown"):
				md = p["remediation_markdown"]
				canon_comp[pno] = p.get("remediation_composite")
				canon_src[pno] = p["remediation_method"]
			else:
				md, _ = diagrams.remove_unverified_diagrams(canon_md[pno], page_image)
			md = images.place_figures(md, figures, pno)
			canon_md[pno] = finish_images(md, page_image)
			store.set_canonical(p["name"], canon_md[pno], canon_comp[pno], canon_src[pno])


def remediate_pdf(  # noqa: C901
	source_document: str,
	pdf_path: str,
	scope: str = "all",
	project_context: str = "",
	instruction: str = "",
	progress_cb: Callable[[int, int], None] | None = None,
	page_cb: Callable[..., None] | None = None,
	stage_cb: Callable[[str], None] | None = None,
	event_cb: Callable[[str, dict], None] | None = None,
	adopt: bool = True,
	sectionize: bool = True,
) -> dict:
	"""Re-read the pages in `scope`. With `adopt=False` each result is only recorded as the
	page's remediation candidate, so the canonical text, the sections and the wiki stay as
	they are and review offers the new version."""
	pdf_path = str(pdf_path)
	judge_all = bool(settings.get("judge_all_pages"))
	recall_tol = float(settings.get("cleanup_recall_tolerance"))
	dpi = int(settings.get("render_dpi"))

	pages = store.get_pages(source_document)
	targets = [p for p in pages if is_target(p, scope)]
	if targets and not llm.has_openrouter():
		raise ReadableError("OpenRouter key not set — remediation needs cloud models.")
	target_names = {p["name"] for p in targets}
	total = len(targets)

	# Pages outside the scope keep the version they already publish.
	canon_md = {p["page_no"]: p["canonical_markdown"] or p["baseline_markdown"] or "" for p in pages}
	canon_comp = {p["page_no"]: store.effective_composite(p) for p in pages}
	canon_src = {p["page_no"]: p["canonical_source"] or "baseline" for p in pages}

	doc_cost = 0.0
	stop_reason = None
	key_error: KeyRejectedError | None = None
	needs_sync = adopt and any(p["name"] not in target_names and _needs_canonical_sync(p) for p in pages)
	if targets or needs_sync:
		workers = min(MAX_WORKERS, max(1, int(settings.get("remediation_workers") or 1)))
		site = frappe.local.site
		with fitz.open(pdf_path) as doc:
			repeated = images.repeated_images(doc)
			if needs_sync:
				_sync_non_target_canonical(
					pages, target_names, doc, repeated, canon_md, canon_comp, canon_src
				)
			if targets:
				furniture = det.find_furniture_lines([doc[p["page_no"] - 1].get_text("text") for p in pages])
				with ThreadPoolExecutor(max_workers=workers) as pool:

					def start(p: dict) -> tuple[tuple, Future]:
						page = doc[p["page_no"] - 1]
						data_url = pdf_utils.png_to_data_url(pdf_utils.render_png(page, dpi=dpi))
						page_regions = regions.find_regions(page)
						figures = images.page_figures(page, repeated, p["name"], p["page_no"])
						base_md, base_notes = diagrams.remove_unverified_diagrams(
							p["baseline_markdown"] or "", p["image"] or ""
						)
						reads = pool.submit(
							read_page,
							site,
							data_url,
							base_md,
							with_cleanup=p["kind"] != "visual",
							paid_md=paid_read(p),
							project_context=project_context,
							instruction=instruction,
							shape_hint=regions.shape_hint(page_regions),
							figure_hint=images.figure_hint(figures),
						)
						return (p, page.get_text("text"), data_url, figures, base_md, base_notes), reads

					def reads_until_stopped() -> Iterator[tuple[tuple, Future]]:
						nonlocal stop_reason
						for p in targets:
							if key_error or (stop_reason := spend.stop_reason()):
								return
							yield start(p)

					def score(p: dict, markdown: str, gt: str, data_url: str) -> PageScore:
						"""Without the judge once the key is rejected, so a page that was paid for is kept."""
						nonlocal key_error
						use_judge = not key_error and (judge_all or p["kind"] == "visual")
						img = data_url if use_judge else None
						try:
							return score_page(
								p["page_no"],
								markdown,
								gt,
								image_data_url=img,
								use_judge=use_judge,
								page_kind=p["kind"],
							)
						except KeyRejectedError as error:
							key_error = error
							return score(p, markdown, gt, data_url)

					for i, (
						(p, gt, data_url, figures, base_md, base_notes),
						(reads, read_metrics),
					) in enumerate(as_completed_within(reads_until_stopped(), workers)):
						rejected = [read for read in reads.values() if isinstance(read, KeyRejectedError)]
						key_error = key_error or next(iter(rejected), None)
						if len(rejected) == len(reads):
							# Not recorded, so the page stays pending and Retry reads it.
							continue
						kind = p["kind"]
						page_image = p["image"] or ""
						llm.reset_metrics()
						candidates: list[tuple] = []
						errors: list[str] = list(base_notes)
						base_ps = score(p, base_md, gt, data_url)

						try:
							vlm_md = images.place_figures(outcome(reads["vlm"]), figures, p["page_no"])
							vlm_md, diagram_notes = diagrams.remove_unverified_diagrams(vlm_md, page_image)
							errors.extend(diagram_notes)
							vlm_ps = score(p, vlm_md, gt, data_url)
							is_unjudged = key_error and kind == "visual" and vlm_ps.judge_score is None
							if is_unjudged:
								errors.append(f"vlm failed: {note_failure(key_error)}")
							is_better = not is_unjudged and vlm_ps.composite > base_ps.composite
							candidates.append(("vlm", vlm_md, vlm_ps, is_better))
						except Exception as e:
							errors.append(f"vlm failed: {note_failure(e)}")
						if kind != "visual":
							try:
								clean_md, clean_notes = diagrams.remove_unverified_diagrams(
									images.place_figures(outcome(reads["cleanup"]), figures, p["page_no"]),
									page_image,
								)
								errors.extend(clean_notes)
								clean_ps = score(p, clean_md, gt, data_url)
								base_cr = det.content_recall(gt, base_md, furniture)
								new_cr = det.content_recall(gt, clean_md, furniture)
								candidates.append(
									("cleanup", clean_md, clean_ps, new_cr >= base_cr - recall_tol)
								)
							except Exception as e:
								errors.append(f"cleanup failed: {note_failure(e)}")

						winner = pick_winner(candidates, base_ps.composite, base_md)
						best = best_composite(candidates, base_ps.composite)
						if best < float(settings.get("escalate_threshold")):
							errors.append(
								f"every candidate scored below the escalate threshold (best {best}) — "
								"kept the best available read; this page needs a human"
							)
						record = (
							winner
							or next((c for c in candidates if c[0] == "vlm"), None)
							or (candidates[0] if candidates else None)
						)
						if record:
							method, new_md, new_ps, _ = record
							adopted = adopt and winner is not None
							notes = "; ".join([*(new_ps.notes or []), *errors]) or None
							store.set_remediation(
								p["name"], method, finish_images(new_md, page_image), new_ps, adopted, notes
							)
							new_composite = new_ps.composite
						else:
							method, adopted, new_composite = "vlm", False, base_ps.composite
							store.set_remediation(
								p["name"], "vlm", "", base_ps, False, "; ".join(errors) or None
							)

						if adopted:
							canon_md[p["page_no"]] = record[1]
							canon_comp[p["page_no"]] = new_composite
							canon_src[p["page_no"]] = method
						else:
							canon_md[p["page_no"]] = base_md
							canon_comp[p["page_no"]] = p["composite"]
							canon_src[p["page_no"]] = "baseline"
						canon_md[p["page_no"]] = finish_images(
							images.place_figures(canon_md[p["page_no"]], figures, p["page_no"]), page_image
						)

						if adopt:
							with events.suspended_indexing():
								store.set_canonical(
									p["name"],
									canon_md[p["page_no"]],
									canon_comp[p["page_no"]],
									canon_src[p["page_no"]],
								)

						page_metrics = read_metrics + llm.get_metrics()
						page_cost = store.add_page_cost(p["name"], page_metrics)
						doc_cost += page_cost
						store.add_document_cost(source_document, page_cost)

						if page_cb:
							page_cb(
								p["page_no"],
								total,
								method,
								adopted,
								base_ps.composite,
								new_composite,
								page_metrics,
								any(error.startswith("vlm failed") for error in errors),
							)
						if progress_cb:
							progress_cb(i + 1, total)

	if key_error:
		raise key_error
	if stop_reason:
		frappe.throw(stop_reason, spend.SpendingStoppedError)

	if not adopt:
		return {
			"targets": total,
			"adopted": 0,
			"canonical_mean": frappe.db.get_value("Source Document", source_document, "canonical_mean"),
			"sections": frappe.db.count("Source Section", {"source_document": source_document}),
			"cost": round(doc_cost, 6),
		}

	comps = [c for c in canon_comp.values() if c is not None]
	canonical_mean = round(sum(comps) / len(comps), 3) if comps else None
	store.set_canonical_mean(source_document, canonical_mean)

	if sectionize:
		llm.reset_metrics()
		n_sections = rebuild_sections(
			source_document, pdf_path, stage_cb, project_context=project_context, event_cb=event_cb
		)
		sectionize_cost = store.cost_of(llm.get_metrics())
		doc_cost += sectionize_cost
		store.add_document_cost(source_document, sectionize_cost)
	else:
		n_sections = frappe.db.count("Source Section", {"source_document": source_document})

	adopted_count = sum(1 for src in canon_src.values() if src != "baseline")
	return {
		"targets": total,
		"adopted": adopted_count,
		"canonical_mean": canonical_mean,
		"sections": n_sections,
		"cost": round(doc_cost, 6),
	}

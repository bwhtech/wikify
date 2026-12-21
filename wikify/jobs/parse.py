"""Parse job — the walking skeleton's spine (Slice 1b).

Parse, improve and sectionize every page of an Import's PDF, then build the
draft wiki and land the Import in `In Review`. Streams progress and log lines.
"""

from __future__ import annotations

from functools import partial

import fitz
import frappe
from frappe.utils import now_datetime

from wikify import categories
from wikify.engine import activity, is_page_parsed, llm, parse_pdf, remediate_pdf, store
from wikify.engine.sectionize import sectionize_document, tag_document_sections
from wikify.jobs._util import (
	log,
	log_engine_event,
	log_remediated_page,
	project_context,
	publish_progress,
	start_run,
)
from wikify.jobs.generate import build_draft


def run(import_name: str) -> None:
	imp = frappe.get_doc("Wikify Import", import_name)
	start_run()
	try:
		_ImportRunner(imp).execute()
	except Exception as error:
		imp.db_set("status", "In Review" if imp.wiki_space else "Failed")
		imp.db_set("error", frappe.get_traceback())
		frappe.db.commit()  # nosemgrep
		log(
			import_name,
			"error",
			"parse",
			"Parse failed, see error on the import",
			meta={"error": str(error) or type(error).__name__},
			event="import.error",
		)
		raise


class _ImportRunner:
	def __init__(self, imp) -> None:
		self.imp = imp
		self.import_name = imp.name
		self.context = project_context(imp)
		self.pdf_path = ""
		self.pdf_total = 0
		self.source_document: str | None = None
		self.prior_events: set[str] = set()
		self.read_cached = False
		self.remediated_any = False
		self.sections_cached = False
		self.n_sections = 0

	def execute(self) -> None:
		self.imp.db_set("started_at", now_datetime())
		publish_progress(self.import_name, 0, "Parsing", status="Processing")

		self.source_document = self._resolve_source_document()
		self.prior_events = _latest_stage_events(self.import_name)
		self.pdf_path = frappe.get_doc("File", {"file_url": self.imp.pdf}).get_full_path()
		self.pdf_total = _pdf_page_count(self.pdf_path)

		cached_pages = self._cached_parse_count()
		self._log_start(cached_pages)
		if self.context:
			log(
				self.import_name,
				"info",
				"parse",
				f"Using project context ({len(self.context)} chars)",
				event="parse.context",
			)

		self._read_pages(cached_pages)
		self._improve_pages()
		self._split_sections()
		self._tag_sections()
		self._build_wiki()

	def _resolve_source_document(self) -> str | None:
		sd = self.imp.source_document
		if sd and frappe.db.exists("Source Document", sd):
			return sd
		sd = frappe.db.get_value(
			"Source Document", {"import": self.import_name}, "name", order_by="creation desc"
		)
		if sd:
			self.imp.db_set("source_document", sd)
		return sd

	def _cached_parse_count(self) -> int:
		if not self.source_document:
			return 0
		pages = store.get_pages(self.source_document)
		return len({p["page_no"] for p in pages if 1 <= p["page_no"] <= self.pdf_total and is_page_parsed(p)})

	def _is_parse_complete(self, cached_pages: int) -> bool:
		if not self.source_document or cached_pages < self.pdf_total:
			return False
		page_count, mean_score = frappe.db.get_value(
			"Source Document", self.source_document, ["page_count", "mean_score"]
		)
		return page_count == self.pdf_total and mean_score is not None

	def _log_start(self, cached_pages: int) -> None:
		if not self.source_document:
			log(
				self.import_name,
				"info",
				"parse",
				f"Starting parse of {self.imp.import_title}",
				event="parse.start",
			)
			return
		meta: dict = {"resumed": True}
		if 0 < cached_pages < self.pdf_total:
			meta.update(
				{
					"cached": cached_pages,
					"total": self.pdf_total,
					"remaining": self.pdf_total - cached_pages,
				}
			)
			msg = (
				f"Continuing parse of {self.imp.import_title} ({cached_pages}/{self.pdf_total} pages cached)"
			)
		else:
			msg = f"Continuing import of {self.imp.import_title}"
		log(self.import_name, "info", "parse", msg, meta=meta, event="parse.start")

	def _read_pages(self, cached_pages: int) -> None:
		if self._is_parse_complete(cached_pages):
			self.read_cached = True
			self._event("parse.cached", {"pages": self.pdf_total})
			return

		if cached_pages and self.pdf_total:
			publish_progress(
				self.import_name,
				cached_pages / self.pdf_total * 100,
				f"Parsing page {cached_pages}/{self.pdf_total}",
			)

		self.source_document = parse_pdf(
			self.pdf_path,
			title=self.imp.import_title,
			import_name=self.import_name,
			pdf_url=self.imp.pdf,
			project=self.imp.project,
			project_context=self.context,
			progress_cb=self._parse_progress,
			page_cb=self._log_parsed_page,
			stage_cb=self._stage,
			sectionize=False,
			source_document=self.source_document,
			on_document=self._link_source_document,
		)
		self.imp.db_set("source_document", self.source_document)

	def _link_source_document(self, sd: str) -> None:
		self.source_document = sd
		self.imp.db_set("source_document", sd)
		publish_progress(self.import_name, 0, "Parsing")

	def _improve_pages(self) -> None:
		pages = store.get_pages(self.source_document)
		page_count = len(pages)
		pending = [p for p in pages if not p.get("remediation_method")]
		adopted_count = sum(1 for p in pages if (p.get("canonical_source") or "baseline") != "baseline")
		has_sections = (
			frappe.db.count("Source Section", {"source_document": self.source_document}) > 0
			or "sections.done" in self.prior_events
		)

		if (
			self.read_cached
			and has_sections
			and (not pending or "remediate.skipped" in self.prior_events or not llm.has_openrouter())
		):
			if not pending:
				self._event("remediate.cached", {"pages": page_count, "adopted": adopted_count})
			else:
				log(
					self.import_name,
					"warn",
					"remediate",
					"VLM pass skipped: no OPENROUTER_KEY, pages are baseline-only",
					event="remediate.skipped",
				)
			self.sections_cached = True
			return

		if not llm.has_openrouter():
			log(
				self.import_name,
				"warn",
				"remediate",
				"VLM pass skipped: no OPENROUTER_KEY, pages are baseline-only",
				event="remediate.skipped",
			)
			return

		if not pending:
			remediate_pdf(self.source_document, self.pdf_path, scope="pending", sectionize=False)
			adopted_count = sum(
				1
				for p in store.get_pages(self.source_document)
				if (p.get("canonical_source") or "baseline") != "baseline"
			)
			self._event("remediate.cached", {"pages": page_count, "adopted": adopted_count})
			return

		cached = page_count - len(pending)
		remaining = len(pending)
		self.remediated_any = True
		if cached:
			label = (
				"Improving 1 remaining page" if remaining == 1 else f"Improving {remaining} remaining pages"
			)
			meta = {"pages": remaining, "cached": cached, "total": page_count}
			msg = f"Remediating {remaining} remaining pages ({cached}/{page_count} cached)"
		else:
			label = "Improving 1 page" if page_count == 1 else f"Improving {page_count} pages"
			meta = {"pages": page_count}
			msg = f"Remediating all {page_count} pages (dual-pass)"

		publish_progress(self.import_name, (cached / page_count * 100) if page_count else 0, label)
		log(self.import_name, "info", "remediate", msg, meta=meta, event="remediate.start")

		def rem_progress_cb(done: int, _total: int) -> None:
			overall = cached + done
			publish_progress(
				self.import_name,
				(overall / page_count * 100) if page_count else 100,
				f"Improving page {overall}/{page_count}",
			)

		result = remediate_pdf(
			self.source_document,
			self.pdf_path,
			scope="pending",
			project_context=self.context,
			progress_cb=rem_progress_cb,
			page_cb=partial(log_remediated_page, self.import_name),
			stage_cb=self._stage,
			event_cb=self._event,
			sectionize=False,
		)
		log(
			self.import_name,
			"info",
			"remediate",
			f"Remediation done: {result['adopted']}/{page_count} adopted, ${result['cost'] or 0:.4f}",
			meta={"cost": result["cost"], "adopted": result["adopted"], "targets": result["targets"]},
			event="remediate.done",
		)

	def _split_sections(self) -> None:
		if self.sections_cached and not self.remediated_any:
			self.n_sections = frappe.db.count("Source Section", {"source_document": self.source_document})
			self._event(
				"sections.cached",
				{"sections": self.n_sections, "top_level": store.count_top_sections(self.source_document)},
			)
			return

		self._stage("Building section tree")
		llm.reset_metrics()
		self.n_sections = sectionize_document(self.source_document, self.pdf_path, self.context)
		store.add_document_cost(self.source_document, store.cost_of(llm.get_metrics()))
		self._event(
			"sections.done",
			{"sections": self.n_sections, "top_level": store.count_top_sections(self.source_document)},
		)

	def _should_tag_sections(self) -> bool:
		return bool(self.n_sections and not frappe.flags.in_test and categories.page_tag_filter())

	def _tag_sections(self) -> None:
		if not self._should_tag_sections():
			return
		if self.sections_cached and "tags.done" in self.prior_events:
			count = len(store.get_sections_to_tag(self.source_document))
			self._event("tags.cached", {"sections": count})
			return
		if llm.has_openrouter():
			tag_document_sections(
				self.source_document,
				self.n_sections,
				self._stage,
				self.context,
				self._event,
				skip_tagged=self.sections_cached,
			)
		else:
			self._event("tags.skipped", {"reason": "no_model"})

	def _build_wiki(self) -> None:
		mean_score, page_count = frappe.db.get_value(
			"Source Document", self.source_document, ["mean_score", "page_count"]
		)
		self.imp.db_set("page_count", page_count)
		log(
			self.import_name,
			"info",
			"parse",
			f"Parsed {page_count} pages into {self.n_sections} sections, mean score {mean_score}",
			meta={"pages": page_count, "sections": self.n_sections, "mean": mean_score},
			event="parse.done",
		)

		publish_progress(self.import_name, 100, "Building wiki")
		build_draft(self.imp, stage_cb=self._stage)
		self.imp.db_set("completed_at", now_datetime())
		publish_progress(self.import_name, 100, "Ready for review", status="In Review")

	def _parse_progress(self, done: int, total: int) -> None:
		publish_progress(self.import_name, done / total * 100, f"Parsing page {done}/{total}")

	def _stage(self, label: str) -> None:
		publish_progress(self.import_name, 100, label)

	def _event(self, event: str, meta: dict) -> None:
		log_engine_event(self.import_name, event, meta)

	def _log_parsed_page(self, page_no, total, kind, score, metrics) -> None:
		cost = sum(m["cost"] for m in metrics if m.get("cost")) or None
		meta = {
			"page_no": page_no,
			"total": total,
			"kind": kind,
			"composite": score.composite,
			"verdict": score.verdict,
		}
		if metrics:
			meta["cost"] = cost
			meta["models"] = [m["model"] for m in metrics]
		suffix = f" — {score.verdict} {score.composite}"
		if cost:
			suffix += f" (${cost:.4f})"
		log(
			self.import_name,
			"info",
			"parse",
			f"Page {page_no}/{total} ({kind}){suffix}",
			meta,
			"parse.page",
		)


def _pdf_page_count(pdf_path: str) -> int:
	with fitz.open(pdf_path) as doc:
		return doc.page_count


def _latest_stage_events(import_name: str) -> set[str]:
	rows = frappe.get_all(
		"Import Log Entry",
		filters={"import": import_name},
		fields=["details"],
		order_by="creation asc, idx_seq asc",
		limit_page_length=0,
	)
	seen: set[str] = set()
	for row in rows:
		event = activity.load(row.details).get("event")
		if event == "sections.done":
			seen.add("sections.done")
			seen.discard("tags.done")
			seen.discard("tags.skipped")
			seen.discard("tags.error")
		elif event in ("remediate.skipped", "tags.done", "tags.skipped", "tags.error"):
			seen.add(event)
	return seen

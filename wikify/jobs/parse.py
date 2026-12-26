"""Parse job — the walking skeleton's spine (Slice 1b).

Parse, improve and sectionize every page of an Import's PDF, then build the
draft wiki and land the Import in `In Review`. Streams progress and log lines.
"""

from __future__ import annotations

import fitz
import frappe
from frappe import _
from frappe.utils import now_datetime

from wikify import categories
from wikify.engine import activity, is_page_parsed, llm, parse_pdf, remediate_pdf, spend, store
from wikify.engine.remediate import is_target
from wikify.engine.sectionize import sectionize_document, tag_document_sections
from wikify.jobs._util import (
	SupersededRunError,
	assert_import_run_owner,
	claim_import_run,
	log,
	log_engine_event,
	log_remediated_page,
	project_context,
	publish_progress,
	start_run,
)
from wikify.jobs.generate import build_draft
from wikify.source_pdf import PdfRefusedError, assert_within_limits, find_import_file

STOPS = (spend.SpendingStoppedError, PdfRefusedError)


def run(import_name: str) -> None:
	imp = frappe.get_doc("Wikify Import", import_name)
	run_id = start_run()
	claim_import_run(import_name, run_id)
	try:
		_ImportRunner(imp, run_id).execute()
	except SupersededRunError:
		frappe.db.rollback()
		return
	except Exception as error:
		is_stop = isinstance(error, STOPS)
		# A stop comes between two pages, so the finished pages and their cost are kept.
		if not is_stop:
			frappe.db.rollback()
		try:
			assert_import_run_owner(import_name, run_id)
		except SupersededRunError:
			return
		wiki_space = frappe.db.get_value("Wikify Import", import_name, "wiki_space")
		status = "In Review" if wiki_space else "Failed"
		imp.db_set("error", str(error) if is_stop else frappe.get_traceback())
		frappe.db.commit()  # nosemgrep
		log(
			import_name,
			"error",
			"parse",
			"Parse failed, see error on the import",
			meta={"error": str(error) or type(error).__name__},
			event="import.error",
		)
		progress = frappe.db.get_value("Wikify Import", import_name, "stage_progress")
		publish_progress(import_name, progress, "Parsing failed", status=status)
		if not is_stop:
			raise


class _ImportRunner:
	def __init__(self, imp, run_id: str) -> None:
		self.imp = imp
		self.import_name = imp.name
		self.run_id = run_id
		self.context = project_context(imp)
		self.pdf_path = ""
		self.pdf_total = 0
		self.source_document: str | None = None
		self.prior_events: set[str] = set()
		self.read_cached = False
		self.sections_cached = False
		self.n_sections = 0

	def execute(self) -> None:
		self._check_owner()
		self.imp.db_set("started_at", now_datetime())
		self.pdf_path = self._find_pdf()
		if not self.imp.thumbnail:
			self.imp.make_thumbnail()
		publish_progress(self.import_name, 0, "Parsing", status="Processing")

		self.source_document = self._resolve_source_document()
		self.prior_events = _latest_stage_events(self.import_name, self.source_document)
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

	def _check_owner(self) -> None:
		assert_import_run_owner(self.import_name, self.run_id)

	def _find_pdf(self) -> str:
		file = find_import_file(self.import_name)
		if not file:
			frappe.throw(_("The PDF of this document is missing. Upload it again as a new document."))
		assert_within_limits(file, page_sizes=True)
		return file.get_full_path()

	def _resolve_source_document(self) -> str | None:
		sd = self.imp.source_document
		if sd and not frappe.db.exists("Source Document", sd):
			sd = None
		if not sd:
			sd = frappe.db.get_value(
				"Source Document", {"import": self.import_name}, "name", order_by="creation desc"
			)
		if not sd:
			return None
		sd_pdf, sd_title, sd_project = frappe.db.get_value("Source Document", sd, ["pdf", "title", "project"])
		if sd_pdf and sd_pdf != self.imp.pdf:
			frappe.delete_doc("Source Document", sd, ignore_permissions=True, force=True)
			self.imp.db_set("source_document", None)
			return None
		if self.imp.source_document != sd:
			self.imp.db_set("source_document", sd)
		updates = {}
		if self.imp.import_title and sd_title != self.imp.import_title:
			updates["title"] = self.imp.import_title
		if sd_project != self.imp.project:
			updates["project"] = self.imp.project
		if updates:
			frappe.db.set_value("Source Document", sd, updates)
		return sd

	def _cached_parse_count(self) -> int:
		if not self.source_document:
			return 0
		pages = store.get_page_states(self.source_document)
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
		self._check_owner()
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
		if cached_pages >= self.pdf_total:
			self.read_cached = True
			self._event("parse.cached", {"pages": self.pdf_total})

	def _link_source_document(self, sd: str) -> None:
		self._check_owner()
		self.source_document = sd
		self.imp.db_set("source_document", sd)
		publish_progress(self.import_name, 0, "Parsing")

	def _improve_pages(self) -> None:
		self._check_owner()
		pages = store.get_page_states(self.source_document)
		page_count = len(pages)
		pending = [p for p in pages if is_target(p, "pending")]
		adopted_count = sum(1 for p in pages if (p.get("canonical_source") or "baseline") != "baseline")
		sections_done = "sections.done" in self.prior_events and bool(
			frappe.db.exists("Source Section", {"source_document": self.source_document})
		)

		if self.read_cached and sections_done and (not pending or not llm.has_openrouter()):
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

		if not pending:
			remediate_pdf(self.source_document, self.pdf_path, scope="pending", sectionize=False)
			adopted_count = sum(
				1
				for p in store.get_page_states(self.source_document)
				if (p.get("canonical_source") or "baseline") != "baseline"
			)
			self._event("remediate.cached", {"pages": page_count, "adopted": adopted_count})
			return

		if not llm.has_openrouter():
			if any(not p.get("canonical_source") for p in pages):
				remediate_pdf(self.source_document, self.pdf_path, scope="none", sectionize=False)
			log(
				self.import_name,
				"warn",
				"remediate",
				"VLM pass skipped: no OPENROUTER_KEY, pages are baseline-only",
				event="remediate.skipped",
			)
			return

		cached = page_count - len(pending)
		remaining = len(pending)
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
			self._check_owner()
			overall = cached + done
			publish_progress(
				self.import_name,
				(overall / page_count * 100) if page_count else 100,
				f"Improving page {overall}/{page_count}",
			)

		def rem_page_cb(*args) -> None:
			self._check_owner()
			log_remediated_page(self.import_name, *args)

		result = remediate_pdf(
			self.source_document,
			self.pdf_path,
			scope="pending",
			project_context=self.context,
			progress_cb=rem_progress_cb,
			page_cb=rem_page_cb,
			stage_cb=self._stage,
			event_cb=self._event,
			sectionize=False,
		)
		self._check_owner()
		log(
			self.import_name,
			"info",
			"remediate",
			f"Remediation done: {result['adopted']}/{page_count} adopted, ${result['cost'] or 0:.4f}",
			meta={"cost": result["cost"], "adopted": result["adopted"], "targets": result["targets"]},
			event="remediate.done",
		)

	def _split_sections(self) -> None:
		self._check_owner()
		if self.sections_cached:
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
			{
				"source_document": self.source_document,
				"sections": self.n_sections,
				"top_level": store.count_top_sections(self.source_document),
			},
		)

	def _should_tag_sections(self) -> bool:
		return bool(self.n_sections and not frappe.flags.in_test and categories.page_tag_filter())

	def _tag_sections(self) -> None:
		self._check_owner()
		if not self._should_tag_sections():
			return
		if self.sections_cached and "tags.done" in self.prior_events:
			count = len(store.get_sections_to_tag(self.source_document))
			self._event("tags.cached", {"sections": count})
			return
		if llm.has_openrouter():
			llm.reset_metrics()
			try:
				tag_document_sections(
					self.source_document,
					self.n_sections,
					self._stage,
					self.context,
					self._event,
					skip_tagged=self.sections_cached,
				)
			finally:
				store.add_document_cost(self.source_document, store.cost_of(llm.get_metrics()))
		else:
			self._event("tags.skipped", {"reason": "no_model"})

	def _build_wiki(self) -> None:
		self._check_owner()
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
		self._check_owner()
		self.imp.db_set("completed_at", now_datetime())
		publish_progress(self.import_name, 100, "Ready for review", status="In Review")

	def _parse_progress(self, done: int, total: int) -> None:
		self._check_owner()
		publish_progress(self.import_name, done / total * 100, f"Parsing page {done}/{total}")

	def _stage(self, label: str) -> None:
		self._check_owner()
		publish_progress(self.import_name, 100, label)

	def _event(self, event: str, meta: dict) -> None:
		self._check_owner()
		log_engine_event(self.import_name, event, meta)

	def _log_parsed_page(self, page_no, total, kind, score, metrics) -> None:
		self._check_owner()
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


def _latest_stage_events(import_name: str, source_document: str | None) -> set[str]:
	rows = frappe.get_all(
		"Import Log Entry",
		filters={"import": import_name},
		fields=["details"],
		order_by="creation asc, idx_seq asc",
		limit_page_length=0,
	)
	seen: set[str] = set()
	for row in rows:
		meta = activity.load(row.details)
		event = meta.get("event")
		if event in ("parse.page", "remediate.start", "remediate.page", "remediate.done") or (
			event == "parse.start" and not meta.get("resumed")
		):
			seen.discard("sections.done")
			seen.discard("tags.done")
		elif event == "sections.done":
			event_sd = meta.get("source_document")
			if not event_sd or event_sd == source_document:
				seen.add("sections.done")
			else:
				seen.discard("sections.done")
			seen.discard("tags.done")
		elif event == "tags.done" and not meta.get("failed_batches"):
			seen.add("tags.done")
	return seen

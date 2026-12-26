"""Section tagging pass: assign page-level Tags to a document's Source Sections.

Runs in batches of `BATCH_SIZE` after sections are built during parse and remediate.
Reuses existing Tags values (matching case- and space-insensitively) and creates new
Wikify Category rows under the page-level Tags filter only when no existing tag fits.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

import frappe

from wikify import categories
from wikify.engine import llm, spend, store
from wikify.engine.loader.tagger import tag_sections

BATCH_SIZE = 20


class _TagCatalog:
	"""Index of one page-level filter's values, reloaded before each batch so mid-run
	admin renames, merges, or removals never leave stale category names."""

	def __init__(self, filter_name: str):
		self.filter_name = filter_name
		self.created = 0
		self.labels: list[str] = []
		self.name_by_norm: dict[str, str] = {}
		self.label_by_norm: dict[str, str] = {}
		self.reload()

	def reload(self) -> None:
		rows = frappe.get_all(
			"Wikify Category",
			filters={"filter": self.filter_name},
			fields=["name", "label"],
			order_by="label asc",
		)
		self.labels = [row.label for row in rows]
		self.name_by_norm = {categories.normalize(row.label): row.name for row in rows}
		self.label_by_norm = {categories.normalize(row.label): row.label for row in rows}

	def resolve(self, labels: list[str], allow_multiple: bool) -> tuple[list[str], list[str]]:
		# Slice BEFORE creating new Wikify Category rows so single-value filters never
		# create unused orphan tags.
		picked = labels if allow_multiple else labels[:1]
		names: list[str] = []
		resolved: list[str] = []
		for label in picked:
			key = categories.normalize(label)
			cat_name = self.name_by_norm.get(key)
			if not cat_name:
				cat_name, is_new = categories.ensure_value(self.filter_name, label)
				stored = frappe.db.get_value("Wikify Category", cat_name, "label") or label
				self.name_by_norm[key] = cat_name
				self.label_by_norm[key] = stored
				self.labels.append(stored)
				if is_new:
					self.created += 1
			names.append(cat_name)
			resolved.append(self.label_by_norm[key])
		return names, resolved


def partition_sections(source_document: str, filter_name: str) -> tuple[list[dict], int]:
	sections = store.get_sections_to_tag(source_document)
	if not sections:
		return [], 0
	tagged_names = store.get_tagged_section_names([s["name"] for s in sections], filter_name)
	pending = [s for s in sections if s["name"] not in tagged_names]
	return pending, len(sections) - len(pending)


def tag_document(
	source_document: str,
	progress_cb: Callable[[int, int, str, list[str]], None] | None = None,
	project_context: str = "",
	call_model: Callable[[str], str] | None = None,
	skip_tagged: bool = False,
) -> dict:
	"""Tag every content-bearing Source Section of `source_document`.

	Writes `Wikify Category Link` rows on each Source Section and returns
	`{"sections": n, "tagged": m, "untagged": u, "created": c, "failed_batches": f, "by_tag": {...}}`.
	A single failing batch is logged and skipped so later batches still complete. A spending
	stop ends the run, and the finished batches keep their tags.
	"""
	filter_name = categories.page_tag_filter()
	if not filter_name or (call_model is None and not llm.has_openrouter()):
		return {
			"sections": 0,
			"tagged": 0,
			"untagged": 0,
			"created": 0,
			"failed_batches": 0,
			"by_tag": {},
		}

	if skip_tagged:
		sections, _ = partition_sections(source_document, filter_name)
	else:
		sections = store.get_sections_to_tag(source_document)
	total = len(sections)
	if not total:
		return {
			"sections": 0,
			"tagged": 0,
			"untagged": 0,
			"created": 0,
			"failed_batches": 0,
			"by_tag": {},
		}

	catalog = _TagCatalog(filter_name)
	counts: Counter[str] = Counter()
	tagged = 0
	failed_batches = 0

	for start in range(0, total, BATCH_SIZE):
		if call_model is None:
			spend.assert_allowed()
		batch = sections[start : start + BATCH_SIZE]
		allow_multiple = bool(frappe.db.get_value("Wikify Filter", filter_name, "allow_multiple"))
		catalog.reload()
		try:
			batch_labels = tag_sections(
				batch,
				catalog.labels,
				project_context=project_context,
				call_model=call_model,
			)
			for section, labels in zip(batch, batch_labels, strict=True):
				category_names, resolved_labels = catalog.resolve(labels, allow_multiple)
				if category_names:
					categories.set_values(
						section["name"], filter_name, category_names, doctype=categories.SECTION
					)
					tagged += 1
					counts.update(resolved_labels)
		except Exception:
			failed_batches += 1
			frappe.log_error(title=f"Wikify section tagging batch failed for {source_document}")
		if progress_cb:
			done = min(start + len(batch), total)
			progress_cb(done, total, batch[-1].get("title") or "", [])

	return {
		"sections": total,
		"tagged": tagged,
		"untagged": total - tagged,
		"created": catalog.created,
		"failed_batches": failed_batches,
		"by_tag": dict(counts),
	}

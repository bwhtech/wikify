"""Classification pass (Slice 6): tag a doc's Source Sections with a `section_type`.

Ported from the POC `pipeline.classify_document`. The taxonomy is read from the
`Section Type` master, so a corpus can extend it without touching code. Sections go to
the LLM in batches of `BATCH_SIZE` per call, run one after another: each call resolves
the key and model through Frappe (`engine.settings` → `frappe.local`), which isn't safe
across worker threads.

Run eagerly at the end of both parse and remediate (after the tree is rebuilt), and
on demand via the reclassify job after manual tree edits.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

from wikify.engine import store
from wikify.engine.loader.classifier import classify_sections

BATCH_SIZE = 20


def classify_document(
	source_document: str,
	progress_cb: Callable[[int, int, str, str], None] | None = None,
	project_context: str = "",
) -> dict:
	"""Classify every section of a doc against the Section Type taxonomy.

	Writes `section_type` on each Source Section and returns
	`{"sections": n, "by_type": {type: count}}`. `progress_cb(done, total, title, type)`
	streams per-section progress for the reclassify job's live log. `project_context`
	steers the classifier with the owning project's domain hints (blank = v0.1 behavior).
	"""
	taxonomy = store.get_section_taxonomy()
	sections = store.get_sections_to_classify(source_document)
	total = len(sections)
	counts: Counter[str] = Counter()
	for start in range(0, total, BATCH_SIZE):
		batch = sections[start : start + BATCH_SIZE]
		labels = classify_sections(batch, taxonomy, project_context=project_context)
		store.set_section_types(
			{section["name"]: label for section, label in zip(batch, labels, strict=True)}
		)
		for done, (section, section_type) in enumerate(zip(batch, labels, strict=True), start + 1):
			counts[section_type] += 1
			if progress_cb:
				progress_cb(done, total, section["title"] or "", section_type)
	return {"sections": total, "by_type": dict(counts)}

"""Pick category values for a document from its outline and opening text.

Free of DocType access: the caller passes the filters and a `call_model(prompt) -> str`.
See specs/1.0/02-categories.md section 4."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from wikify.engine.loader.context import context_block

OUTLINE_LINES = 200
SAMPLE_PAGES = 3
SAMPLE_CHARS = 12_000
EVIDENCE_CHARS = 160
NEW_VALUES_PER_FILTER = 2


@dataclass
class FilterSpec:
	name: str
	description: str = ""
	allow_multiple: bool = False
	ai_can_add: bool = False
	values: list[str] = field(default_factory=list)


@dataclass
class Pick:
	filter: str
	value: str
	is_new: bool
	page_no: int
	evidence: str


@dataclass
class Suggestion:
	picks: list[Pick] = field(default_factory=list)
	skipped: list[dict] = field(default_factory=list)

	def as_meta(self) -> dict:
		return {"picks": [asdict(pick) for pick in self.picks], "skipped": self.skipped}


def suggest(
	title: str,
	outline: str,
	sample: str,
	filters: list[FilterSpec],
	call_model: Callable[[str], str],
	project_context: str = "",
) -> Suggestion:
	if not filters:
		return Suggestion()
	answer = call_model(prompt(title, outline, sample, filters, project_context))
	return clean(parse_picks(answer), filters)


def clean(raw_picks: list, filters: list[FilterSpec]) -> Suggestion:
	by_name = {normalize(spec.name): spec for spec in filters}
	suggestion = Suggestion()
	new_counts: dict[str, int] = {}
	for raw in raw_picks:
		spec = by_name.get(normalize(str(raw.get("filter") or "")))
		value = " ".join(str(raw.get("value") or "").split())
		page_no = as_page(raw.get("page_no"))
		evidence = " ".join(str(raw.get("evidence") or "").split())[:EVIDENCE_CHARS]
		if not spec or not value or not page_no or not evidence:
			continue
		existing = next((label for label in spec.values if normalize(label) == normalize(value)), None)
		taken = [pick for pick in suggestion.picks if pick.filter == spec.name]
		if existing is None and not spec.ai_can_add:
			suggestion.skipped.append({"filter": spec.name, "value": value})
			continue
		if existing is None and new_counts.get(spec.name, 0) >= NEW_VALUES_PER_FILTER:
			continue
		if (taken and not spec.allow_multiple) or any(
			normalize(pick.value) == normalize(existing or value) for pick in taken
		):
			continue
		if existing is None:
			new_counts[spec.name] = new_counts.get(spec.name, 0) + 1
		suggestion.picks.append(Pick(spec.name, existing or value, existing is None, page_no, evidence))
	return suggestion


def build_outline(sections: list[dict]) -> str:
	"""`sections` in reading order, each with title, level, page_start and page_end."""
	lines = [
		"  " * max((section.get("level") or 1) - 1, 0)
		+ f"{section['title']} (p.{section.get('page_start')}-{section.get('page_end')})"
		for section in sections
	]
	return "\n".join(lines[:OUTLINE_LINES])


def build_sample(pages: list[tuple[int, str]], top_sections: list[dict]) -> str:
	"""The first pages in full, then the first paragraph of each top-level section."""
	parts = [f"--- Page {page_no} ---\n{text.strip()}" for page_no, text in pages[:SAMPLE_PAGES]]
	for section in top_sections:
		if paragraph := first_paragraph(section.get("markdown") or ""):
			parts.append(f"--- {section['title']} (p.{section.get('page_start')}) ---\n{paragraph}")
	return "\n\n".join(parts)[:SAMPLE_CHARS]


def prompt(title: str, outline: str, sample: str, filters: list[FilterSpec], project_context: str) -> str:
	return (
		context_block(project_context)
		+ "Sort this document into the filters below, so readers can find it.\n\n"
		+ "Rules:\n"
		+ "- Pick a value only when the text supports it. Skip a filter when nothing fits.\n"
		+ "- Prefer an existing value. Write it exactly as listed.\n"
		+ "- Suggest a new value only for a filter that allows new values, and only when no "
		+ "existing value fits. Keep it short: one to three words, in title case.\n"
		+ "- A filter that takes one value gets at most one pick.\n"
		+ f"- For each pick, quote at most {EVIDENCE_CHARS} characters of the text that "
		+ "shows it, and give the PDF page number of that quote.\n\n"
		+ 'Answer with JSON: {"picks": [{"filter": "...", "value": "...", "is_new": false, '
		+ '"page_no": 1, "evidence": "..."}]}\n\n'
		+ "FILTERS:\n"
		+ "\n".join(describe(spec) for spec in filters)
		+ f"\n\nTITLE: {title}\n\nOUTLINE:\n{outline}\n\nTEXT:\n{sample}\n"
	)


def describe(spec: FilterSpec) -> str:
	count = "more than one value" if spec.allow_multiple else "one value"
	adding = "new values allowed" if spec.ai_can_add else "existing values only"
	values = "; ".join(spec.values) or "none yet"
	about = f" {spec.description.strip()}" if spec.description else ""
	return f"- {spec.name} ({count}, {adding}).{about} Values: {values}"


def parse_picks(answer: str) -> list:
	try:
		picks = json.loads(answer or "{}").get("picks")
		if isinstance(picks, str):
			# The Claude CLI backend's open object schema returns the list JSON-encoded.
			picks = json.loads(picks)
	except (ValueError, AttributeError):
		return []
	return [pick for pick in picks if isinstance(pick, dict)] if isinstance(picks, list) else []


def first_paragraph(markdown: str) -> str:
	for block in markdown.split("\n\n"):
		block = block.strip()
		if block and not block.startswith(("#", "|", "!", "<")):
			return block
	return ""


def as_page(value) -> int | None:
	try:
		page = int(value)
	except (TypeError, ValueError):
		return None
	return page if page > 0 else None


def normalize(label: str) -> str:
	return "".join(label.split()).casefold()

"""The fixes offered for each issue. A fix that edits the wiki carries `make`, which
returns the new content of the wiki page; `review.actions` writes it."""

from __future__ import annotations

from wikify.engine import llm
from wikify.engine.lint import close_fences, fix_table_separators, lint_markdown, pad_ragged_rows

USE_LABELS = {
	"preview": "Use the new reading",
	"vlm": "Use the vision model version",
	"cleanup": "Use the cleaned-up version",
	"baseline": "Use the first parse",
}


def suggestions_for(issue: dict, row: dict | None, section: dict | None, taxonomy: list[str]) -> list[dict]:
	"""`row` is the issue's page or section, `section` the one whose wiki page holds it."""
	builder = {
		"page_low_score": page_suggestions,
		"page_vision_failed": page_suggestions,
		"page_image_only": page_suggestions,
		"section_lint": lambda issue, row, section: lint_suggestions(issue, section),
		"section_other_type": lambda issue, row, section: type_suggestions(taxonomy),
		"doc_vision_failed": lambda issue, row, section: [retry_vision()] if llm.has_openrouter() else [],
		"doc_unclassified": lambda issue, row, section: [reclassify()],
	}[issue["code"]]
	found = builder(issue, row, section)
	if found and not any(s["recommended"] for s in found):
		found[0]["recommended"] = True
	return found


def page_suggestions(issue: dict, page: dict, section: dict | None) -> list[dict]:
	if not section:
		return []
	found = []
	rebuildable = can_rebuild(section)
	if rebuildable and (candidate := alternative(page)):
		found.append(use_candidate(page, candidate, section))
	if rebuildable and llm.has_openrouter():
		found.append(reparse())
	if page.image and page.image not in section.content:
		found.append(page_image(page, section))
	return found


# (lint code, suggestion id, label, detail, outcome, safe, fix)
LINT_FIXES = [
	(
		"missing_separator",
		"fix_separators",
		"Add the missing table header lines",
		"Inserts one |---| row under each table header. Nothing else changes.",
		"Added the missing table header lines",
		True,
		fix_table_separators,
	),
	(
		"unclosed_fence",
		"close_fence",
		"Close the code block at the end",
		"Adds the closing fence after the last line. Nothing else changes.",
		"Closed the code block",
		True,
		close_fences,
	),
	(
		"ragged_row",
		"pad_rows",
		"Fill short rows with empty cells",
		"Makes the table render, but a cell can still sit in the wrong column. Check the change.",
		"Filled short table rows",
		False,
		pad_ragged_rows,
	),
]


def lint_suggestions(issue: dict, section: dict) -> list[dict]:
	codes = {i["code"] for i in issue["lint"]}
	content = section.content
	found = [
		suggestion(
			fix_id,
			label,
			detail,
			outcome=outcome,
			safe=safe,
			recommended=safe,
			make=lambda fix=fix: fix(content),
		)
		for code, fix_id, label, detail, outcome, safe, fix in LINT_FIXES
		if code in codes
	]
	if rebuilt := rebuilt_content(section):
		found.append(
			suggestion(
				"rebuild_from_pages",
				"Rebuild this page from the PDF",
				"Reads the page again from the PDF text it came from. Edits made to this page are replaced.",
				outcome="Rebuilt the page from the PDF",
				recommended=not any(s["safe"] for s in found),
				make=lambda: rebuilt,
			)
		)
	return found


def can_rebuild(section: dict) -> bool:
	"""A leaf section that owns its pages. A group spans its children's pages, and a
	neighbour sharing a page would have its text copied in."""
	from wikify.engine.sectionize import overlapping_sections

	return bool(
		not section.is_group
		and section.page_start
		and section.page_end
		and not overlapping_sections(section.name)
	)


def section_content(section: dict, overrides: dict[int, str] | None = None) -> str:
	"""The wiki page text rebuilt from the section's PDF pages, links included."""
	import frappe

	from wikify.engine.generate import link_page_refs
	from wikify.engine.sectionize import rebuild_section_markdown

	markdown = rebuild_section_markdown(section.name, dry_run=True, overrides=overrides)["markdown"]
	route = frappe.db.get_value("Wiki Document", section.wiki_document, "route")
	return link_page_refs(section.source_document, markdown or f"# {section.title}\n", route)


def rebuilt_content(section: dict) -> str | None:
	"""The rebuilt page, when that is lint-clean and actually different."""
	if not can_rebuild(section):
		return None
	content = section_content(section)
	if content.strip() == section.content.strip() or lint_markdown(content):
		return None
	return content


def type_suggestions(taxonomy: list[str]) -> list[dict]:
	return [
		suggestion(
			"set_type",
			"Pick a section type",
			"Sets the type used by Explore and the Pages tab.",
			options=taxonomy,
		)
	]


def reparse() -> dict:
	return suggestion(
		"reparse",
		"Re-read the page with the vision model",
		"Reads the page image again, about 10 to 30 seconds. You see the change before anything is written.",
		on_request=True,
	)


def reclassify() -> dict:
	return suggestion(
		"reclassify",
		"Classify all sections",
		"Runs the classifier over every section. Progress shows on the import.",
		recommended=True,
	)


def retry_vision() -> dict:
	return suggestion(
		"retry_vision",
		"Run the vision pass again on these pages",
		"Reads each failed page again in the background. The wiki does not change. A page that "
		"still scores low shows up here with the new version to use.",
		recommended=True,
	)


def use_candidate(page: dict, candidate: dict, section: dict) -> dict:
	current = page.canonical_composite
	better = candidate["composite"] is not None and (current is None or candidate["composite"] > current)
	detail = f"Scores {candidate['composite']:.2f}" if candidate["composite"] is not None else "Not scored"
	if current is not None:
		detail += f". The version in use scores {current:.2f}."
	if candidate["source"] == "preview" and page.preview_instruction:
		detail += f' You asked: "{page.preview_instruction.rstrip(".")}".'
	detail += " The wiki page is rebuilt from its PDF pages, so earlier edits to it are replaced."
	return suggestion(
		"use_candidate",
		USE_LABELS.get(candidate["source"], "Use the other version"),
		detail,
		outcome=f"{USE_LABELS.get(candidate['source'], 'Used the other version')} of page {page.page_no}",
		recommended=better,
		confidence=candidate["composite"],
		instruction=page.preview_instruction if candidate["source"] == "preview" else None,
		make=lambda: section_content(section, {page.page_no: candidate["markdown"]}),
	)


def page_image(page: dict, section: dict) -> dict:
	return suggestion(
		"page_image",
		"Add the page as an image",
		"Keeps the text and adds a picture of the whole page under it, so nothing on the page is lost.",
		outcome=f"Added page {page.page_no} as an image",
		make=lambda: f"{section.content.rstrip()}\n\n![Page {page.page_no}]({page.image})\n".lstrip(),
	)


def ask_agent(proposal: dict) -> dict:
	return suggestion(
		"ask_agent",
		"Use the assistant's edit",
		f'You asked: "{proposal["instruction"].rstrip(".")}".',
		outcome="Applied the assistant's edit",
		recommended=True,
		instruction=proposal["instruction"],
		make=lambda: proposal["content"],
	)


def alternative(page: dict) -> dict | None:
	"""The stored version of the page that is not the one in use, if it has content. A
	fresh re-read comes first, then whichever pipeline version is not adopted."""
	candidates = [
		(page.remediation_markdown, page.remediation_composite, page.remediation_method),
		(page.baseline_markdown, page.composite, "baseline"),
	]
	if page.remediation_adopted:
		candidates.reverse()
	candidates.insert(0, (page.preview_markdown, page.preview_composite, "preview"))
	current = (page.canonical_markdown or "").strip()
	for markdown, composite, source in candidates:
		if source and (markdown or "").strip() not in ("", current):
			return {"markdown": markdown, "composite": composite, "source": source}
	return None


def suggestion(
	id: str,
	label: str,
	detail: str,
	*,
	outcome: str | None = None,
	safe: bool = False,
	recommended: bool = False,
	confidence: float | None = None,
	options: list[str] | None = None,
	on_request: bool = False,
	instruction: str | None = None,
	make=None,
) -> dict:
	return {
		"id": id,
		"label": label,
		"detail": detail,
		"outcome": outcome,
		"safe": safe,
		"recommended": recommended,
		"confidence": confidence,
		"options": options,
		"on_request": on_request,
		"instruction": instruction,
		"make": make,
	}

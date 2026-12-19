"""Assign concise topic tags to document sections via the configured outline model.

Free of DocType reads: the caller passes section dicts and the current list of existing
tag labels. Prefers existing tags and creates new ones only when no existing tag fits a
section.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from wikify.engine import llm, settings
from wikify.engine.loader.context import context_block

MALFORMED_RETRIES = 2
CONTENT_CHARS = 1500
MAX_TAGS_PER_SECTION = 3
MAX_NEW_PER_SECTION = MAX_TAGS_PER_SECTION
MAX_TAG_LEN = 60

_NUMERIC_ONLY_RE = re.compile(r"^[\d.\-/\s]+$")


def normalize(label: str) -> str:
	return "".join(label.split()).casefold()


def clean_label(raw: object) -> str:
	text = " ".join(str(raw or "").lstrip("#").split()).strip(" ,;:-")
	if not text or len(text) > MAX_TAG_LEN or _NUMERIC_ONLY_RE.match(text):
		return ""
	return text


def tag_sections(
	sections: list[dict],
	existing_tags: list[str],
	project_context: str = "",
	call_model: Callable[[str], str] | None = None,
) -> list[list[str]]:
	"""Return a list of 0..3 tag labels per section in `sections`, in order.

	When `call_model` is omitted and no OpenRouter/model key is configured, returns empty
	tag lists so parsing still completes cleanly. Retries once for any section numbers
	omitted by the model.
	"""
	if not sections:
		return []
	if call_model is None and not llm.has_openrouter():
		return [[] for _ in sections]
	prompt = build_prompt(sections, existing_tags, project_context)
	raw_tags = request_tags(prompt, call_model=call_model)
	missing = [idx for idx in range(len(sections)) if str(idx + 1) not in raw_tags]
	if missing:
		retry_sections = [sections[idx] for idx in missing]
		retry_raw = request_tags(
			build_prompt(retry_sections, existing_tags, project_context),
			call_model=call_model,
		)
		for retry_num, orig_idx in enumerate(missing, 1):
			if str(retry_num) in retry_raw:
				raw_tags[str(orig_idx + 1)] = retry_raw[str(retry_num)]
	return clean_batch(raw_tags, len(sections), existing_tags)


def build_prompt(sections: list[dict], existing_tags: list[str], project_context: str = "") -> str:
	existing = json.dumps(existing_tags, ensure_ascii=False) if existing_tags else "[]"
	return (
		f"{context_block(project_context)}"
		"Assign 1 to 3 concise topic tags to each numbered wiki section below, so readers can "
		"filter wiki pages by topic.\n\n"
		"Rules:\n"
		"- First check EXISTING TAGS. Whenever one or more existing tags fit a section, pick "
		"ONLY from EXISTING TAGS (using the exact spelling) and do NOT invent a new tag.\n"
		"- Create a new tag ONLY when none of the EXISTING TAGS classify the section.\n"
		"- Keep any new tag short (1 to 3 words, Title Case, e.g. 'Hostel Rules', 'Fee Refund'), "
		"general enough to reuse on other pages, and never include section numbers.\n"
		"- Every numbered section MUST appear in the JSON response.\n"
		"- Respond ONLY as JSON mapping every section number to a list of tag strings: "
		'{"tags": {"1": ["Tag A"], "2": ["Tag A", "Tag B"]}}.\n\n'
		f"EXISTING TAGS (JSON array): {existing}\n\n"
		+ "\n\n".join(section_block(number, section) for number, section in enumerate(sections, 1))
	)


def section_block(number: int, section: dict) -> str:
	content = (section.get("markdown") or "")[:CONTENT_CHARS]
	path = (section.get("hierarchy_path") or "").strip()
	header = f"SECTION {number}\nTITLE: {section.get('title') or ''}"
	if path and path != (section.get("title") or ""):
		header += f"\nPATH: {path}"
	return f"{header}\nCONTENT (truncated):\n{content}"


def request_tags(prompt: str, call_model: Callable[[str], str] | None = None) -> dict:
	last_error: Exception | None = None
	for _ in range(MALFORMED_RETRIES + 1):
		if call_model is not None:
			raw = call_model(prompt)
		else:
			response = llm.chat_completion(
				settings.get("outline_model"),
				[{"role": "user", "content": prompt}],
				label="tag",
				response_format={"type": "json_object"},
				max_tokens=4096,
				timeout=300,
			)
			raw = response["choices"][0]["message"]["content"] or "{}"
		try:
			parsed = json.loads(raw or "{}")
			tags = parsed.get("tags") if isinstance(parsed, dict) else None
			if isinstance(tags, str):
				# The Claude CLI backend's open object schema returns nested values JSON-encoded.
				tags = json.loads(tags)
			if not isinstance(tags, dict):
				raise ValueError(f"tagger returned no tags map: {tags!r}")
			return tags
		except (ValueError, KeyError, IndexError, TypeError) as err:
			last_error = err
	raise ValueError(f"tagger returned malformed JSON after {MALFORMED_RETRIES + 1} tries: {last_error}")


def clean_batch(raw_tags: dict, count: int, existing_tags: list[str]) -> list[list[str]]:
	"""Clean and enforce reuse-first rules for a batch of `count` sections."""
	existing_by_norm = {normalize(tag): tag for tag in existing_tags if clean_label(tag)}
	created_by_norm: dict[str, str] = {}
	results: list[list[str]] = []

	for number in range(1, count + 1):
		raw = raw_tags.get(str(number))
		if isinstance(raw, str):
			candidates = [raw]
		elif isinstance(raw, list):
			candidates = raw
		else:
			candidates = []

		matched_existing: list[str] = []
		matched_new: list[str] = []
		seen: set[str] = set()

		for item in candidates:
			label = clean_label(item)
			if not label:
				continue
			key = normalize(label)
			if key in seen:
				continue
			seen.add(key)
			if key in existing_by_norm:
				matched_existing.append(existing_by_norm[key])
			else:
				matched_new.append(created_by_norm.get(key, label))

		if matched_existing:
			results.append(matched_existing[:MAX_TAGS_PER_SECTION])
		else:
			picked = matched_new[:MAX_NEW_PER_SECTION]
			for label in picked:
				created_by_norm.setdefault(normalize(label), label)
			results.append(picked)

	return results

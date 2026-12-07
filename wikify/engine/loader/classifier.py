"""Tag sections with a `section_type` via OpenRouter.

Ported from the POC `loader/classifier.py`. The taxonomy comes from the `Section Type`
master (passed in, so the corpus can extend it), the model id comes from
`Wikify Settings`, and the call goes through `engine.llm`. Sections are classified in
batches, one call per batch, so a 200-section manual takes about ten calls, not 200.
"""

from __future__ import annotations

import json

from wikify.engine import llm, settings
from wikify.engine.loader.context import context_block

# A dropped call must not be recorded as "other" (that conflates a real verdict with a
# lost call and tanks Explore quality). `llm` retries network failures; a malformed reply
# is asked again here, and anything left over raises.
MALFORMED_RETRIES = 2
CONTENT_CHARS = 1500


def classify_sections(sections: list[dict], taxonomy: list[str], project_context: str = "") -> list[str]:
	"""One taxonomy label per `{"title", "markdown"}` section, in order.

	Without a key every section is `"other"`, so a parse with no key still completes.
	"""
	if not llm.has_openrouter() or not taxonomy:
		return ["other"] * len(sections)
	prompt = (
		f"Classify each numbered document section into exactly one of: {', '.join(taxonomy)}.\n"
		"Respond ONLY as JSON mapping every section number to its label: "
		'{"types": {"1": "<label>", "2": "<label>"}}.\n\n'
		f"{context_block(project_context)}"
		+ "\n\n".join(section_block(number, section) for number, section in enumerate(sections, 1))
	)
	types = request_types(prompt)
	labels = [types.get(str(number)) for number in range(1, len(sections) + 1)]
	return [label if label in taxonomy else "other" for label in labels]


def section_block(number: int, section: dict) -> str:
	content = (section["markdown"] or "")[:CONTENT_CHARS]
	return f"SECTION {number}\nTITLE: {section['title'] or ''}\nCONTENT (truncated):\n{content}"


def request_types(prompt: str) -> dict:
	for attempt in range(MALFORMED_RETRIES + 1):
		response = llm.chat_completion(
			settings.get("classifier_model"),
			[{"role": "user", "content": prompt}],
			label="classify",
			response_format={"type": "json_object"},
			max_tokens=4096,
			timeout=300,
		)
		try:
			types = json.loads(response["choices"][0]["message"]["content"] or "{}").get("types")
			if isinstance(types, str):
				# The Claude CLI backend's open object schema returns nested values JSON-encoded.
				types = json.loads(types)
			if not isinstance(types, dict):
				raise ValueError(f"classifier returned no types: {types!r}")
			return types
		except ValueError:
			if attempt == MALFORMED_RETRIES:
				raise

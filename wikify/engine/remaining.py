"""What an import that stopped, or that waits for a worker, still has to do."""

from __future__ import annotations

from typing import TypedDict

from wikify.engine import estimate, is_page_parsed, llm, store
from wikify.engine.remediate import is_target
from wikify.source_pdf import count_pages, find_import_file


class PagesLeft(TypedDict):
	total: int
	finished: int
	estimate: estimate.Estimate | None


def count_pages_left(imp) -> PagesLeft | None:
	"""None when the PDF is gone or cannot be opened. A finished page is read and improved, so its AI
	work is not done again."""
	try:
		total = count_pages(find_import_file(imp.name))
	except Exception:
		return None
	states = store.get_page_states(imp.source_document) if imp.source_document else []
	finished = len({page["page_no"] for page in states if page["page_no"] <= total and is_finished(page)})
	return {"total": total, "finished": finished, "estimate": estimate.for_pages(total - finished)}


def is_finished(page: dict) -> bool:
	needs_improving = llm.has_openrouter() and is_target(page, "pending")
	return is_page_parsed(page) and not needs_improving

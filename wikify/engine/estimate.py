"""What reading pages with AI will probably cost and take, going by the documents this site finished.

Only recent documents count, because an admin can switch to a cheaper or a dearer model. Their cost
includes the splitting and the tagging, which are a few percent of it."""

from __future__ import annotations

from typing import TypedDict

from wikify.engine import spend, store

RECENT_DOCUMENTS = 20


class Estimate(TypedDict):
	cost: float
	seconds: float | None


def for_pages(pages: int) -> Estimate | None:
	"""US dollars and seconds of work, without the wait in the queue. None when there is no document
	to go by, or when AI work is not paid for. `seconds` alone is None when no run was timed in full."""
	per_page = for_one_page()
	if not per_page:
		return None
	seconds = per_page["seconds"]
	return {"cost": per_page["cost"] * pages, "seconds": None if seconds is None else seconds * pages}


def for_one_page() -> Estimate | None:
	documents = store.get_finished_documents(RECENT_DOCUMENTS) if spend.is_paid() else []
	if not documents:
		return None
	timed = [document for document in documents if document["seconds"]]
	return {
		"cost": _mean_per_page(documents, "cost"),
		"seconds": _mean_per_page(timed, "seconds") if timed else None,
	}


def _mean_per_page(documents: list[dict], field: str) -> float:
	return sum(document[field] for document in documents) / sum(document["pages"] for document in documents)

"""What the fixes of a review cost before anyone runs them. Two fixes call AI: the re-read of a page
and the vision pass on the failed pages. The others only edit the wiki page."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from wikify.engine import estimate, spend
from wikify.engine.review.rules import is_vision_failed

if TYPE_CHECKING:
	from wikify.engine.review.queue import ReviewQueue

# One worker of an import takes 10 to 15 seconds for a page. Re-reads have one worker, imports have several,
# so the seconds of `estimate` are too few for them.
REREAD_SECONDS = 15


class AiWork(TypedDict):
	pages: int
	cost: float | None
	seconds: float | None


def auto_fix_plan(queue: ReviewQueue) -> dict:
	"""The spots that Auto-fix would fix now, how, and what the AI work costs. `ai_stopped` says why
	no AI work may start."""
	fixes = [(found, queue.recommended(found)) for found in queue.fixable()]
	ai = ai_work(queue, [fix for _, fix in fixes])
	return {
		"spots": [
			{
				"id": found["id"],
				"title": found["title"],
				"target": found["target"],
				"fix": fix["label"],
				"uses_ai": ai_pages(queue, fix) > 0,
			}
			for found, fix in fixes
		],
		"open": len(queue.open),
		"ai": ai,
		"ai_stopped": spend.stop_reason() if ai["pages"] else None,
	}


def ai_work(queue: ReviewQueue, fixes: list[dict]) -> AiWork:
	"""`cost` and `seconds` are None when there is nothing to go by."""
	pages = sum(ai_pages(queue, fix) for fix in fixes)
	if not pages:
		return {"pages": 0, "cost": 0, "seconds": 0}
	rereads = sum(fix["id"] == "reparse" for fix in fixes)
	expected = estimate.for_pages(pages)
	seconds = rereads * REREAD_SECONDS
	if in_parallel := pages - rereads:
		parallel = estimate.for_pages(in_parallel)
		known = parallel and parallel["seconds"] is not None
		seconds = seconds + parallel["seconds"] if known else None
	return {"pages": pages, "cost": expected["cost"] if expected else None, "seconds": seconds}


def ai_pages(queue: ReviewQueue, fix: dict) -> int:
	if fix["id"] == "reparse":
		return 1
	if fix["id"] == "retry_vision":
		return sum(is_vision_failed(page) for page in queue.pages)
	return 0

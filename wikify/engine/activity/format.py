from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from wikify.engine.activity.runs import Run


def load(meta) -> dict:
	if isinstance(meta, dict):
		return meta
	try:
		return json.loads(meta or "{}") or {}
	except ValueError:
		return {}


def last_time(run: Run, *events: str):
	entry = run.last(*events)
	return entry and entry["creation"]


def to_datetime(value) -> datetime:
	return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def percent(score: float) -> int:
	return round(score * 100)


def plural(count: int, word: str) -> str:
	return f"{count} {word if count == 1 else word + 's'}"


def sentence(slug: str) -> str:
	words = slug.replace("_", " ").strip()
	return words[:1].upper() + words[1:]


def join(*parts) -> str | None:
	return " · ".join(part for part in parts if part) or None

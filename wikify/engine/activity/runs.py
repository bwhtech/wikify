"""Group log entries into runs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from wikify.engine.activity.format import load, to_datetime

STALE_AFTER = timedelta(minutes=10)
SKIPPED = {"parse.context", "import.retry"}
KIND_OF_EVENT = {
	"parse.start": "import",
	"vision.start": "vision",
	"build.done": "build",
	"build.error": "build",
	"review.fix_all": "fix_all",
	"review.fixed": "review",
	"review.fine": "review",
	"review.undo": "review",
	"assistant": "assistant",
	"bulk_edit": "assistant",
	"wiki.edit": "edit",
	"publish": "publish",
	"import.error": "import",
	"import.cancel": "cancel",
}
GROUPED_KINDS = {"review", "assistant", "edit", "legacy"}


@dataclass
class Context:
	user: str
	now: datetime
	status: str
	fixing: bool = False
	full_name: Callable[[str], str] = str
	has_tag_filter: bool = True


@dataclass
class Run:
	id: str
	kind: str
	job: bool
	entries: list[dict] = field(default_factory=list)

	def all(self, event: str) -> list[dict]:
		return [entry["meta"] for entry in self.entries if entry["event"] == event]

	def first(self, event: str) -> dict | None:
		return next((entry for entry in self.entries if entry["event"] == event), None)

	def last(self, *events: str) -> dict | None:
		return next((entry for entry in reversed(self.entries) if entry["event"] in events), None)

	def has(self, *events: str) -> bool:
		return any(entry["event"] in events for entry in self.entries)


def group(entries: list[dict]) -> list[Run]:
	runs: list[Run] = []
	by_id: dict[str, Run] = {}
	for entry in entries:
		meta = load(entry.get("details"))
		event = meta.get("event")
		if event in SKIPPED:
			continue
		row = {**entry, "meta": meta, "event": event}
		run = find_run(runs, by_id, row)
		run.entries.append(row)
	return runs


def find_run(runs: list[Run], by_id: dict[str, Run], row: dict) -> Run:
	event, run_id = row["event"], row["meta"].get("run")
	if run_id:
		if run_id not in by_id:
			by_id[run_id] = Run(run_id, KIND_OF_EVENT.get(event, "import"), job=True)
			runs.append(by_id[run_id])
		return by_id[run_id]
	if event == "import.error":
		found = next((run for run in reversed(runs) if run.kind == "import"), None)
		if found:
			return found
	kind = KIND_OF_EVENT.get(event, "legacy") if event else "legacy"
	previous = runs[-1] if runs else None
	# The timeline names one person per run.
	other_editor = kind == "edit" and previous and previous.entries[-1]["owner"] != row["owner"]
	if previous and previous.kind == kind and not previous.job and kind in GROUPED_KINDS and not other_editor:
		return previous
	run = Run(f"{kind}-{row['idx_seq']}", kind, job=False)
	runs.append(run)
	return run


def run_state(run: Run, ctx: Context, latest_job: bool, latest_of_kind: bool) -> str:
	"""`running`, `failed` or `done`."""
	if run.has("import.error", "build.error", "vision.error"):
		return "failed"
	if run.kind in ("import", "build") and latest_job and ctx.status == "Processing":
		return "running"
	fresh = ctx.now - to_datetime(run.entries[-1]["creation"]) < STALE_AFTER
	if run.kind == "vision" and latest_of_kind and not run.has("vision.done") and fresh:
		return "running"
	if run.kind == "fix_all" and latest_of_kind and ctx.fixing:
		return "running"
	return "done"


def run_title(run: Run, imports: int) -> str:
	if run.kind == "import":
		start = run.first("parse.start")
		if start and start["meta"].get("resumed"):
			return "Continued the import"
		return "Imported the PDF again" if imports > 1 else "Imported the PDF"
	if run.kind == "assistant":
		return "Assistant edits" if len(run.entries) > 1 else "Assistant edit"
	return {
		"vision": "Ran the vision pass again",
		"build": "Built the wiki again",
		"fix_all": "Ran Auto-fix",
		"review": "Reviewed spots",
		"edit": "Edited the wiki",
		"publish": "Published the wiki",
		"cancel": "Cancelled the import",
		"legacy": "Earlier activity",
	}[run.kind]

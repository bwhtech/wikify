"""Fold an import's log entries into runs and steps for the Activity tab.

A run is one job (its entries share a `run` id in meta) or a streak of user actions of
one kind (review, assistant, publish). Each run becomes plain-English steps. Entries
logged before events existed fold into one "Earlier activity" run."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise

GOOD_QUALITY = 0.9
STALE_AFTER = timedelta(minutes=10)
SKIPPED = {"parse.context", "import.retry"}
TAG_EVENTS = ("tags.start", "tags.progress", "tags.done", "tags.error", "tags.skipped", "tags.cached")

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
	"publish": "publish",
	"import.error": "import",
}
GROUPED_KINDS = {"review", "assistant", "legacy"}

STAGE_LABELS = {
	"parse": "Reading pages",
	"remediate": "Improving pages",
	"tag": "Tagging sections",
	"generate": "Building the wiki",
	"review": "Review",
	"assistant": "Assistant",
}
PAGE_KINDS = {"text": "Text", "mixed": "Text and figures", "visual": "Figure or scan"}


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


def fold(entries: list[dict], ctx: Context) -> list[dict]:
	runs = group(entries)
	latest_job = next((run for run in reversed(runs) if run.kind in ("import", "build")), None)
	latest = {kind: next((run for run in reversed(runs) if run.kind == kind), None) for kind in KINDS}
	imports = 0
	folded = []
	for run in runs:
		imports += run.kind == "import"
		state = run_state(run, ctx, run is latest_job, run is latest[run.kind])
		folded.append(
			{
				"id": run.id,
				"kind": run.kind,
				"title": run_title(run, imports),
				"by": "You"
				if run.entries[0]["owner"] == ctx.user
				else ctx.full_name(run.entries[0]["owner"]),
				"when": run.entries[0]["creation"],
				"steps": KINDS[run.kind](run, ctx, state),
			}
		)
	return folded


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
	if previous and previous.kind == kind and not previous.job and kind in GROUPED_KINDS:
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
		"publish": "Published the wiki",
		"legacy": "Earlier activity",
	}[run.kind]


# --- Import -------------------------------------------------------------------------


def import_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	parsed = (run.first("parse.done") or {}).get("meta", {})
	built = run.has("build.done")
	stages = [
		read_stage(run),
		improve_stage(run),
		sections_stage(run, parsed),
	]
	if run.has(*TAG_EVENTS) or (
		ctx.has_tag_filter and not built and not parsed and state in ("running", "failed")
	):
		stages.append(tags_stage(run))
	stages.append(build_stage(run))
	if built or parsed:
		for stage in stages[:-1] if not built else stages:
			stage["finished"] = True
	return sequence(run, stages, state, retry=state == "failed" and ctx.status == "Failed")


def read_stage(run: Run) -> dict:
	if run.has("parse.cached") and not run.has("parse.page"):
		cached = (run.last("parse.cached") or {}).get("meta", {})
		count = cached.get("pages") or 0
		return {
			"key": "read",
			"icon": "read",
			"titles": (
				f"Reused {plural(count, 'page')}",
				"Reading pages",
				"Read the pages",
				"Could not read the pages",
			),
			"finished": True,
			"end": last_time(run, "parse.cached"),
			"summary": "Kept from earlier run",
		}
	start_meta = (run.first("parse.start") or {}).get("meta", {})
	cached = start_meta.get("cached") or 0
	total_all = start_meta.get("total")
	pages = run.all("parse.page")
	total = (
		start_meta.get("remaining")
		if cached and start_meta.get("remaining")
		else (pages[-1].get("total") if pages else None)
	)
	low = sorted(
		(page for page in pages if page.get("composite") is not None and page["composite"] < GOOD_QUALITY),
		key=lambda page: page["composite"],
	)
	return {
		"key": "read",
		"icon": "read",
		"titles": (
			f"Read {plural(len(pages), 'remaining page')}"
			if cached
			else f"Read {plural(len(pages), 'page')}",
			"Reading remaining pages" if cached else "Reading pages",
			"Read the pages",
			"Could not read the pages",
		),
		"finished": run.has(
			"remediate.start", "remediate.skipped", "remediate.cached", "sections.done", "sections.cached"
		)
		or bool(total and len(pages) >= total),
		"end": last_time(run, "parse.page"),
		"progress": {"done": len(pages), "total": total} if total else None,
		"summary": f"{cached} of {total_all} pages reused from earlier" if cached and total_all else None,
		"detail": {
			"type": "pages",
			"good": len(pages) - len(low),
			"pages": [
				{
					"page_no": page["page_no"],
					"kind": PAGE_KINDS.get(page.get("kind"), sentence(page.get("kind") or "page")),
					"quality": percent(page["composite"]),
				}
				for page in low
			],
		}
		if low
		else None,
	}


def improve_stage(run: Run) -> dict:
	stage = {"key": "improve", "icon": "improve"}
	if run.has("remediate.cached") and not run.has("remediate.page"):
		cached = (run.last("remediate.cached") or {}).get("meta", {})
		count = cached.get("pages") or 0
		return {
			**stage,
			"titles": (
				"Reused improved pages",
				"Improving pages",
				"Improve the pages",
				"Could not improve the pages",
			),
			"finished": True,
			"end": last_time(run, "remediate.cached"),
			"summary": f"{plural(count, 'page')} kept from earlier run" if count else "Kept from earlier run",
		}
	if run.has("remediate.skipped"):
		return {
			**stage,
			"titles": ("Did not improve the pages",) * 2
			+ ("Improve the pages", "Could not improve the pages"),
			"finished": True,
			"end": last_time(run, "remediate.skipped"),
			"note": "No vision model is set up, so every page keeps its first reading.",
		}
	start = run.first("remediate.start")
	start_meta = start["meta"] if start else {}
	cached = start_meta.get("cached") or 0
	total_all = start_meta.get("total")
	pages = run.all("remediate.page")
	done = (run.first("remediate.done") or {}).get("meta", {})
	total = start_meta.get("pages")
	run_adopted = sum(1 for page in pages if page.get("adopted"))
	adopted = run_adopted if cached else done.get("adopted", run_adopted)
	failed = sum(1 for page in pages if page.get("vision_failed"))
	improved = sorted(
		(
			{"page_no": page["page_no"], "before": percent(page["before"]), "after": percent(page["after"])}
			for page in pages
			if page.get("adopted") and page.get("before") is not None and page.get("after") is not None
		),
		key=lambda page: (page["before"] - page["after"], page["page_no"]),
	)
	if cached:
		done_title = (
			f"Improved {plural(adopted, 'remaining page')}"
			if adopted
			else "Kept the first reading of remaining pages"
		)
	else:
		done_title = (
			f"Improved {plural(adopted, 'page')}" if adopted else "Kept the first reading of every page"
		)
	return {
		**stage,
		"titles": (
			done_title,
			"Improving remaining pages" if cached else "Improving pages",
			"Improve the pages",
			"Could not improve the pages",
		),
		"finished": run.has("sections.done", "sections.cached", "remediate.done")
		or bool(total is not None and len(pages) >= total and not run.has("import.error")),
		"end": last_time(run, "remediate.page") or (start and start["creation"]),
		"progress": {"done": len(pages), "total": total} if total else None,
		"summary": f"{cached} of {total_all} pages reused from earlier" if cached and total_all else None,
		"note": vision_note(failed) if failed else None,
		"detail": {"type": "improved", "pages": improved} if improved else None,
	}


def vision_note(failed: int) -> str:
	if failed == 1:
		return "The vision pass failed on 1 page. It keeps its first reading."
	return f"The vision pass failed on {failed} pages. They keep their first reading."


def sections_stage(run: Run, parsed: dict) -> dict:
	if run.has("sections.cached") and not run.has("sections.done"):
		cached = (run.last("sections.cached") or {}).get("meta", {})
		count = cached.get("sections", parsed.get("sections"))
		top = cached.get("top_level")
		return {
			"key": "sections",
			"icon": "sections",
			"titles": (
				f"Reused {plural(count or 0, 'section')}",
				"Splitting into sections",
				"Split into sections",
				"Could not split into sections",
			),
			"finished": True,
			"end": last_time(run, "sections.cached"),
			"summary": join(
				f"Under {plural(top, 'top-level heading')}" if top else None, "Kept from earlier run"
			),
		}
	done = (run.first("sections.done") or {}).get("meta", {})
	count = done.get("sections", parsed.get("sections"))
	top = done.get("top_level")
	return {
		"key": "sections",
		"icon": "sections",
		"titles": (
			f"Split into {plural(count or 0, 'section')}",
			"Splitting into sections",
			"Split into sections",
			"Could not split into sections",
		),
		"finished": run.has("sections.done"),
		"end": last_time(run, "sections.done"),
		"summary": f"Under {plural(top, 'top-level heading')}" if top else None,
	}


def tags_stage(run: Run) -> dict:
	stage = {"key": "tags", "icon": "tags"}
	if run.has("tags.cached") and not run.has("tags.done", "tags.error"):
		cached = (run.last("tags.cached") or {}).get("meta", {})
		count = cached.get("sections") or 0
		return {
			**stage,
			"titles": (
				"Reused section tags",
				"Tagging sections",
				"Tag sections",
				"Could not tag sections",
			),
			"finished": True,
			"end": last_time(run, "tags.cached"),
			"summary": f"{plural(count, 'section')} kept from earlier run"
			if count
			else "Kept from earlier run",
		}
	if run.has("tags.skipped") and not run.has("tags.done", "tags.error"):
		return {
			**stage,
			"titles": ("Did not tag sections",) * 2 + ("Tag sections", "Could not tag sections"),
			"finished": True,
			"end": last_time(run, "tags.skipped"),
			"note": "No AI model is set up, so sections were not tagged.",
		}
	if run.has("tags.error") and not run.has("tags.done"):
		err = (run.last("tags.error") or {}).get("meta", {})
		return {
			**stage,
			"titles": (
				"Could not tag sections",
				"Tagging sections",
				"Tag sections",
				"Could not tag sections",
			),
			"finished": True,
			"end": last_time(run, "tags.error"),
			"note": err.get("error") or "Section tagging failed. You can still add tags manually.",
		}
	start = (run.first("tags.start") or {}).get("meta", {})
	cached_count = start.get("cached") or 0
	total_all = start.get("total")
	progress = (run.last("tags.progress") or {}).get("meta", {})
	total = progress.get("total") or start.get("sections")
	done_count = progress.get("done", 0)
	done = (run.last("tags.done") or {}).get("meta", {})
	tagged = done.get("tagged", 0)
	created = done.get("created", 0)
	failed_batches = done.get("failed_batches", 0)
	by_tag = done.get("by_tag") or {}
	tag_rows = [
		{"label": label, "count": count}
		for label, count in sorted(by_tag.items(), key=lambda item: (-item[1], item[0].casefold()))
	]
	summary = None
	if tag_rows:
		summary = join(plural(len(tag_rows), "tag"), f"{created} new" if created else None)
	if cached_count and total_all:
		summary = join(summary, f"{cached_count} of {total_all} sections reused from earlier")
	note = (
		f"{plural(failed_batches, 'tagging batch')} failed. Remaining sections keep their tags."
		if failed_batches
		else None
	)
	return {
		**stage,
		"titles": (
			(
				f"Tagged {plural(tagged, 'remaining section')}"
				if cached_count
				else f"Tagged {plural(tagged, 'section')}"
			)
			if tagged
			else "No tags applied",
			"Tagging remaining sections" if cached_count else "Tagging sections",
			"Tag sections",
			"Could not tag sections",
		),
		"finished": run.has("tags.done"),
		"end": last_time(run, "tags.done"),
		"progress": {"done": done_count, "total": total} if total else None,
		"summary": summary,
		"note": note,
		"detail": {"type": "tags", "created": created, "tags": tag_rows} if tag_rows else None,
	}


def build_stage(run: Run) -> dict:
	done = (run.first("build.done") or {}).get("meta", {})
	pages, groups = done.get("pages"), done.get("groups")
	return {
		"key": "build",
		"icon": "build",
		"titles": ("Built the wiki", "Building the wiki", "Build the wiki", "Could not build the wiki"),
		"finished": run.has("build.done"),
		"end": last_time(run, "build.done"),
		"summary": f"{plural(pages, 'page')} in {plural(groups, 'group')}" if pages and groups else None,
	}


def sequence(run: Run, stages: list[dict], state: str, retry: bool = False) -> list[dict]:
	"""Steps up to the first unfinished stage are done. That one is running or failed,
	and the rest wait. A run that just stopped drops the stages it never reached."""
	error = (run.last("import.error", "build.error", "vision.error") or {}).get("meta", {}).get("error")
	steps = []
	start = run.entries[0]["creation"]
	current = next((index for index, stage in enumerate(stages) if not stage["finished"]), None)
	for index, stage in enumerate(stages):
		done_title, running_title, pending_title, error_title = stage["titles"]
		step = {
			"id": f"{run.id}-{stage['key']}",
			"icon": stage["icon"],
			"summary": stage.get("summary"),
			"note": stage.get("note"),
			"detail": stage.get("detail"),
			"start": start,
		}
		if current is None or index < current:
			step.update(title=done_title, status="warn" if step["note"] else "done", end=stage["end"])
			start = stage["end"] or start
		elif index == current and state == "running":
			step.update(title=running_title, status="running", progress=stage.get("progress"), detail=None)
		elif index == current and state == "failed":
			step.update(
				title=error_title,
				status="error",
				error=error,
				retry=retry,
				detail=None,
				end=run.entries[-1]["creation"],
			)
		elif state in ("running", "failed"):
			step.update(
				title=pending_title, status="pending", start=None, summary=None, note=None, detail=None
			)
		elif index == current:
			step.update(
				title=running_title,
				status="warn",
				note="This step stopped before it finished.",
				detail=None,
				end=run.entries[-1]["creation"],
			)
		else:
			continue
		steps.append(step)
	if state == "failed" and current is None:
		steps.append(
			{
				"id": f"{run.id}-error",
				"icon": "error",
				"title": "Stopped with an error",
				"status": "error",
				"error": error,
				"retry": retry,
				"start": run.entries[-1]["creation"],
			}
		)
	return steps


# --- Other runs ---------------------------------------------------------------------


def vision_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	start = run.first("vision.start")
	pages = run.all("remediate.page")
	done = (run.first("vision.done") or {}).get("meta", {})
	total = start["meta"].get("pages") if start else None
	failed = done.get("failed", sum(1 for page in pages if page.get("vision_failed")))
	stage = {
		"key": "vision",
		"icon": "improve",
		"titles": (
			f"Read {plural(len(pages) - failed, 'page')} again",
			"Reading pages again",
			"Read the pages again",
			"Could not read the pages again",
		),
		"finished": run.has("vision.done"),
		"end": last_time(run, "vision.done", "remediate.page"),
		"progress": {"done": len(pages), "total": total} if total else None,
		"note": vision_note(failed) if failed else None,
	}
	return sequence(run, [stage], state)


def build_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	stage = build_stage(run)
	stage["titles"] = ("Built the wiki again", *stage["titles"][1:])
	return sequence(run, [stage], state)


def fix_all_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	steps = review_steps(run, ctx, state)
	# Spots run one after another, so each starts when the line before it was logged.
	started = {f"{run.id}-{entry['idx_seq']}": before["creation"] for before, entry in pairwise(run.entries)}
	for step in steps:
		step.update(start=started.get(step["id"], step["start"]), end=step["start"])
	start = (run.first("review.fix_all") or {}).get("meta", {})
	finished = (run.first("review.fix_all_done") or {}).get("meta", {})
	spots = start.get("spots", 0)
	if state == "running":
		steps.append(
			{
				"id": f"{run.id}-fixing",
				"icon": "fix_all",
				"title": "Fixing spots",
				"status": "running",
				"start": run.entries[0]["creation"],
				"progress": {"done": len(steps), "total": spots} if spots else None,
			}
		)
	elif finished and not steps:
		steps.append(
			{
				"id": f"{run.id}-none",
				"icon": "fix_all",
				"title": "No spot had a fix to run",
				"status": "done",
				"start": run.entries[0]["creation"],
			}
		)
	return steps


def review_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	steps = []
	for entry in run.entries:
		meta, event = entry["meta"], entry["event"]
		step = {
			"id": f"{run.id}-{entry['idx_seq']}",
			"start": entry["creation"],
			"status": "done",
			"chat": meta.get("chat"),
		}
		where = meta.get("where")
		if event == "review.fixed":
			step.update(icon="fixed", title=meta.get("title"), summary=join(meta.get("outcome"), where))
		elif event == "review.fine":
			step.update(icon="fine", title=meta.get("title"), summary=join("Marked as fine", where))
		elif event == "review.undo":
			step.update(icon="undo", title=meta.get("title"), summary="Undid the fix")
		elif event == "review.error":
			step.update(icon="error", title="Could not fix a spot", status="error", error=meta.get("error"))
		else:
			continue
		steps.append(step)
	return steps


def assistant_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	return [
		{
			"id": f"{run.id}-{entry['idx_seq']}",
			"icon": "assistant",
			"title": entry["message"],
			"status": "done",
			"start": entry["creation"],
			"chat": entry["meta"].get("chat"),
		}
		for entry in run.entries
	]


def publish_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	meta = run.entries[0]["meta"]
	pages = meta.get("pages")
	return [
		{
			"id": f"{run.id}-publish",
			"icon": "publish",
			"title": "Published the wiki",
			"summary": f"Readers can see {plural(pages, 'page')}" if pages else None,
			"status": "done",
			"start": meta.get("started") or run.entries[0]["creation"],
			"end": run.entries[0]["creation"] if meta.get("started") else None,
		}
	]


def legacy_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	"""One plain step per streak of one stage, showing its last message."""
	blocks: list[list[dict]] = []
	for entry in run.entries:
		if blocks and blocks[-1][0]["stage"] == entry["stage"]:
			blocks[-1].append(entry)
		else:
			blocks.append([entry])
	steps = []
	for block in blocks:
		levels = {entry["level"] for entry in block}
		error = next((entry["message"] for entry in reversed(block) if entry["level"] == "error"), None)
		steps.append(
			{
				"id": f"{run.id}-{block[0]['idx_seq']}",
				"icon": "earlier",
				"title": STAGE_LABELS.get(block[0]["stage"], sentence(block[0]["stage"] or "Activity")),
				"summary": None if error else block[-1]["message"],
				"error": error,
				"status": "error" if error else "warn" if "warn" in levels else "done",
				"start": block[0]["creation"],
				# A streak of user actions can span hours of idle time, so only job stages get a length.
				"end": None if block[0]["stage"] in ("review", "assistant") else block[-1]["creation"],
			}
		)
	return steps


KINDS = {
	"import": import_steps,
	"vision": vision_steps,
	"build": build_steps,
	"fix_all": fix_all_steps,
	"review": review_steps,
	"assistant": assistant_steps,
	"publish": publish_steps,
	"legacy": legacy_steps,
}


# --- Helpers ------------------------------------------------------------------------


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

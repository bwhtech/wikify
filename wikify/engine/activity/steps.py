"""The steps of each kind of run."""

from __future__ import annotations

from itertools import pairwise

from wikify.engine.activity.format import join, last_time, plural, sentence
from wikify.engine.activity.runs import Context, Run
from wikify.engine.activity.stages import (
	build_stage,
	improve_stage,
	read_stage,
	sections_stage,
	tags_stage,
	vision_note,
)

TAG_EVENTS = ("tags.start", "tags.progress", "tags.done", "tags.error", "tags.skipped", "tags.cached")
STAGE_LABELS = {
	"parse": "Reading pages",
	"remediate": "Improving pages",
	"tag": "Tagging sections",
	"generate": "Building the wiki",
	"review": "Review",
	"assistant": "Assistant",
}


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


def edit_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	return [
		{
			"id": f"{run.id}-{entry['idx_seq']}",
			"icon": "edit",
			"title": entry["message"],
			"status": "done",
			"start": entry["creation"],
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


def cancel_steps(run: Run, ctx: Context, state: str) -> list[dict]:
	return [
		{
			"id": f"{run.id}-cancel",
			"icon": "cancel",
			"title": "Stopped the import",
			"summary": "The finished pages are kept",
			"status": "done",
			"start": run.entries[0]["creation"],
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


KINDS = {
	"import": import_steps,
	"vision": vision_steps,
	"build": build_steps,
	"fix_all": fix_all_steps,
	"review": review_steps,
	"assistant": assistant_steps,
	"edit": edit_steps,
	"publish": publish_steps,
	"cancel": cancel_steps,
	"legacy": legacy_steps,
}

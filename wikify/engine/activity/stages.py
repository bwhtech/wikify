"""The stages of an import run. `sequence` in steps.py turns them into steps."""

from __future__ import annotations

from wikify.engine.activity.format import join, last_time, percent, plural, sentence
from wikify.engine.activity.runs import Run

GOOD_QUALITY = 0.9
PAGE_KINDS = {"text": "Text", "mixed": "Text and figures", "visual": "Figure or scan"}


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

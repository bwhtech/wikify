"""Fold an import's log entries into runs and steps for the Activity tab.

A run is one job (its entries share a `run` id in meta) or a streak of user actions of
one kind (review, assistant, publish). Each run becomes plain-English steps. Entries
logged before events existed fold into one "Earlier activity" run."""

from __future__ import annotations

from wikify.engine.activity.format import load, percent
from wikify.engine.activity.runs import Context, group, run_state, run_title
from wikify.engine.activity.steps import KINDS

__all__ = ["Context", "fold", "load", "percent"]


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

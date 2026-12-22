"""Review tools: the spots Wikify flagged in a draft, and the fixes the tray offers for them.
A fix runs the same code as the tray's buttons, so it lands in Done and can be undone."""

from __future__ import annotations

import frappe
from frappe import _

from wikify.agent.context import Ctx
from wikify.agent.registry import Tool
from wikify.api import review as review_api
from wikify.engine.review import ReviewQueue
from wikify.jobs.review import fix_with

LIST_LIMIT = 100
RE_READ = "reparse"
RE_READ_DETAIL = "Reads the PDF page again and writes the new reading to the wiki page. Slow, costs money, and asks the user first."


def describe_spot(queue: ReviewQueue, found: dict) -> str:
	lines = [f"{found['title']} `{found['id']}`", found["reason"]]
	if found not in queue.open:
		lines.append(_("This spot is already settled."))
	if pages := found["pages"]:
		lines.append(f"PDF pages: {pages[0]}-{pages[-1]}." if len(pages) > 1 else f"PDF page: {pages[0]}.")
	fixes = queue.suggestions(found)
	lines += ["Fixes on offer:"] if fixes else [_("No fix is on offer. Edit the wiki page instead.")]
	for fix in fixes:
		suggested = " (suggested)" if fix["recommended"] else ""
		detail = RE_READ_DETAIL if fix["id"] == RE_READ else fix["detail"]
		lines.append(f"- `{fix['id']}`{suggested}: {fix['label']}. {detail}")
	return "\n".join(lines)


def _list_review_spots(ctx: Ctx, args: dict) -> str:
	queue = _queue(ctx, args)
	if not queue.open:
		return _("No open review spots.")
	summary = queue.summary()
	lines = [
		f"Open spots: {summary['open']}. Blocking publishing: {summary['blocks']}. "
		f"Auto-fix can run a fix for: {summary['fixable']}."
	]
	lines += [_listed(queue, found) for found in queue.open[:LIST_LIMIT]]
	hidden = len(queue.open) - LIST_LIMIT
	if hidden > 0:
		lines.append(_("{0} more spots are not listed. Fix these first, then list again.").format(hidden))
	return "\n".join(lines)


def _listed(queue: ReviewQueue, found: dict) -> str:
	target, pages = found["target"], found["pages"]
	where = []
	if pages:
		where.append(f"PDF p.{pages[0]}" + (f"-{pages[-1]}" if len(pages) > 1 else ""))
	if target.get("wiki_document"):
		where.append(f"wiki page '{target['section']}' `{target['wiki_document']}`")
	fix = queue.recommended(found)
	severity = "blocks publishing" if found["severity"] == "blocks" else "needs review"
	return (
		f"- `{found['id']}` {found['title']} ({severity}); {', '.join(where) or 'whole document'}; "
		f"fix: {'`' + fix['id'] + '`' if fix else 'none'}"
	)


def _read_review_spot(ctx: Ctx, args: dict) -> str:
	queue = _queue(ctx, args)
	found = queue.find(args.get("spot"))
	if not found:
		return _("That spot is gone. It may have been fixed. List the spots again.")
	page = found["target"].get("wiki_document")
	on_page = f"\nOn wiki page `{page}`. Read it with read_wiki_page." if page else ""
	return describe_spot(queue, found) + on_page


def _fix_review_spot(ctx: Ctx, args: dict) -> str:
	imp = _import(ctx, args, "write")
	queue = ReviewQueue(imp.source_document, imp.name)
	found = queue.find(args.get("spot"))
	if not found or found not in queue.open:
		return _("That spot is not open any more. List the spots again.")
	result = fix_with(imp, queue, found, args.get("suggestion"))
	still_open = any(spot["id"] == found["id"] for spot in ReviewQueue(imp.source_document).open)
	state = _("The spot is still open.") if still_open else _("The spot is fixed.")
	answer = f"{result['outcome']}. {state}"
	if result.get("wiki_document"):
		answer += " " + _("The user can undo it from the review's Done list.")
	return answer


def _auto_fix_review_spots(ctx: Ctx, args: dict) -> str:
	imp = _import(ctx, args, "write")
	count = review_api.fix_all(imp.name)["count"]
	return _(
		"Auto-fix started on {0} spots and runs in the background. The review tray shows its progress."
	).format(count)


def _import(ctx: Ctx, args: dict, ptype: str):
	name = ctx.default_import(args.get("source_document"))
	if not name:
		frappe.throw(_("No document has the id {0}.").format(args.get("source_document")))
	return review_api.get_import_for_review(name, ptype)


def _queue(ctx: Ctx, args: dict) -> ReviewQueue:
	imp = _import(ctx, args, "read")
	return ReviewQueue(imp.source_document, imp.name)


def _re_reads(call: dict) -> bool:
	return call.get("suggestion") == RE_READ


def _re_read_summary(call: dict) -> str:
	found = _queue(Ctx(session="", user=frappe.session.user), call).find(call.get("spot"))
	if not (found and found["target"].get("wiki_document")):
		return _("Read the PDF page again with the vision model. Takes 10 to 30 seconds and costs money.")
	return _(
		"Read PDF page {0} again with the vision model and use the new reading on the wiki page '{1}'. "
		"Takes 10 to 30 seconds and costs money. You can undo it from Done."
	).format(found["pages"][0], found["target"]["section"])


def _auto_fix_summary(call: dict) -> str:
	return _(
		"Apply the suggested fix to every open spot. Some pages may be read again with the vision "
		"model, which costs money. You can undo any fix from Done."
	)


SOURCE_DOCUMENT = {"type": "string", "description": "The document's id."}
SPOT = {"type": "string", "description": "The spot's id from list_review_spots or current_view."}

TOOLS = [
	Tool(
		name="list_review_spots",
		side="server",
		description=(  # nosemgrep
			"List every open review spot of a draft: what is wrong, where, whether it blocks "
			"publishing, and the id of its suggested fix."
		),
		parameters={
			"type": "object",
			"properties": {"source_document": SOURCE_DOCUMENT},
			"required": ["source_document"],
		},
		handler=_list_review_spots,
	),
	Tool(
		name="read_review_spot",
		side="server",
		description="Read one review spot: why it was flagged and every fix on offer.",
		parameters={
			"type": "object",
			"properties": {"source_document": SOURCE_DOCUMENT, "spot": SPOT},
			"required": ["source_document", "spot"],
		},
		handler=_read_review_spot,
	),
	Tool(
		name="fix_review_spot",
		side="server",
		description=(  # nosemgrep
			"Apply one of the fixes on offer for a review spot, the same as Apply fix in the tray. "
			"`reparse` reads the PDF page again with the vision model first: slow, and costs money."
		),
		parameters={
			"type": "object",
			"properties": {
				"source_document": SOURCE_DOCUMENT,
				"spot": SPOT,
				"suggestion": {"type": "string", "description": "The fix's id, such as fix_separators."},
			},
			"required": ["source_document", "spot", "suggestion"],
		},
		handler=_fix_review_spot,
		confirm=_re_reads,
		confirm_summary=_re_read_summary,
		background=_re_reads,
		mutates=True,
	),
	Tool(
		name="auto_fix_review_spots",
		side="server",
		description=(  # nosemgrep
			"Apply the suggested fix to every open spot of a draft, the same as Auto-fix in the tray. "
			"Use it only when the user asks to fix all of them."
		),
		parameters={
			"type": "object",
			"properties": {"source_document": SOURCE_DOCUMENT},
			"required": ["source_document"],
		},
		handler=_auto_fix_review_spots,
		confirm=True,
		confirm_summary=_auto_fix_summary,
		mutates=True,
	),
]

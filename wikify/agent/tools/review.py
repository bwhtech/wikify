"""Review tools: the spots Wikify flagged in a draft, and the fixes the tray offers for them.
A fix runs the same code as the tray's buttons, so it lands in Done and can be undone."""

from __future__ import annotations

import frappe
from frappe import _

from wikify.agent import cards
from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import find_document, page_bullets, page_label
from wikify.api import review as review_api
from wikify.engine import spend
from wikify.engine.review import ReviewQueue
from wikify.engine.review.actions import where
from wikify.jobs.review import fix_with

LIST_LIMIT = 100
RE_READ = "reparse"
RETRY_VISION = "retry_vision"
REPLACES_PAGE = {RE_READ, "use_candidate", "rebuild_from_pages"}
PAID_FIX_DETAILS = {
	RE_READ: "Reads the PDF page again and writes the new reading to the wiki page. Slow, costs money, and asks the user first.",
	RETRY_VISION: "Reads every failed page again in the background. The wiki does not change. Costs money, and asks the user first.",
}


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
		detail = PAID_FIX_DETAILS.get(fix["id"], fix["detail"])
		text = " ".join(part for part in (detail, fix["warning"]) if part)
		lines.append(f"- `{fix['id']}`{suggested}: {fix['label']}. {text}")
	return "\n".join(lines)


def _list_review_spots(tool_args: dict) -> str:
	queue = _queue(tool_args)
	if not queue.open:
		return _("No open review spots.")
	summary = queue.summary()
	counts = (
		f"Open spots: {summary['open']}. Blocking publishing: {summary['blocks']}. "
		f"Auto-fix can run a fix for: {summary['fixable']}."
	)
	lines = [counts]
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


def _read_review_spot(tool_args: dict) -> str:
	queue = _queue(tool_args)
	found = queue.find(tool_args.get("spot"))
	if not found:
		return _("That spot is gone. It may have been fixed. List the spots again.")
	page = found["target"].get("wiki_document")
	on_page = f"\nOn wiki page `{page}`. Read it with read_wiki_page." if page else ""
	return describe_spot(queue, found) + on_page


def _fix_review_spot(tool_args: dict) -> str:
	imp, queue, found, _fix = _offered_fix(tool_args)
	result = fix_with(imp, queue, found, tool_args.get("suggestion"))
	still_open = any(spot["id"] == found["id"] for spot in ReviewQueue(imp.source_document).open)
	state = _("The spot is still open.") if still_open else _("The spot is fixed.")
	answer = f"{result['outcome']}. {state}"
	if result.get("wiki_document"):
		answer += " " + _("The user can undo it from the review's Done list.")
	return answer


def _offered_fix(tool_args: dict) -> tuple:
	imp = _import(tool_args, "write")
	queue = ReviewQueue(imp.source_document, imp.name)
	found = queue.find(tool_args.get("spot"))
	if not found or found not in queue.open:
		frappe.throw(_("That spot is not open any more. List the spots again."))
	fix = next((fix for fix in queue.suggestions(found) if fix["id"] == tool_args.get("suggestion")), None)
	if not fix:
		frappe.throw(_("That fix is not offered for this spot. Read the spot to see its fixes."))
	return imp, queue, found, fix


def _auto_fix_review_spots(tool_args: dict) -> str:
	imp = _import(tool_args, "write")
	count = review_api.fix_all(imp.name)["count"]
	return _(
		"Auto-fix started on {0} spots and runs in the background. The review tray shows its progress."
	).format(count)


def _import(tool_args: dict, ptype: str):
	name = frappe.db.get_value(
		"Wikify Import", {"source_document": find_document(tool_args.get("source_document"))}
	)
	return review_api.get_import_for_review(name, ptype)


def _queue(tool_args: dict) -> ReviewQueue:
	imp = _import(tool_args, "read")
	return ReviewQueue(imp.source_document, imp.name)


def _re_reads(call: dict) -> bool:
	return call.get("suggestion") == RE_READ


def _fix_card(tool_args: dict) -> str:
	imp, queue, found, fix = _offered_fix(tool_args)
	target = found["target"].get("wiki_document")
	page = page_label(target) if target else cards.quote(where(found))
	if fix["id"] in PAID_FIX_DETAILS:
		spend.assert_allowed()
	if fix["id"] == RETRY_VISION:
		return _(
			"Read again, with the vision model, every PDF page of {0} where the vision pass failed. Runs "
			"in the background and costs money for each page. The wiki does not change."
		).format(cards.quote(imp.import_title))
	if fix["id"] == RE_READ:
		return _(
			"Read PDF page {0} again with the vision model and use the new reading on the wiki page {1}. "
			"Earlier edits to the page are lost. Takes 10 to 30 seconds and costs money. You can undo it "
			"from Done."
		).format(found["pages"][0], page)
	before, after = queue.section_of(found).content, fix["make"]()
	if after == before:
		frappe.throw(_("This fix would not change the wiki page."))
	return "\n\n".join(
		[
			_("Fix the review spot {0} on the wiki page {1}: {2}.").format(
				cards.quote(found["title"]), page, fix["label"]
			),
			cards.diff(before, after),
			_("You can undo it from Done."),
		]
	)


def _fix_list(fixes: list[tuple[dict, dict]]) -> str:
	on_pages, elsewhere = [], []
	for found, fix in fixes:
		if page := found["target"].get("wiki_document"):
			on_pages.append((page, f": {fix['label']}"))
		else:
			elsewhere.append(f"{cards.quote(where(found))}: {fix['label']}")
	return "\n\n".join(part for part in (page_bullets(on_pages), cards.bullets(elsewhere)) if part)


def _auto_fix_card(tool_args: dict) -> str:
	imp, queue = _import(tool_args, "write"), _queue(tool_args)
	spots = queue.fixable()
	if not spots:
		frappe.throw(_("No open spot has a fix to run."))
	fixes = [(found, queue.recommended(found)) for found in spots]
	paid = sum(fix["id"] in PAID_FIX_DETAILS for _found, fix in fixes)
	cost = _("{0} of them use the vision model, which costs money.").format(paid) + " " if paid else ""
	replaced = sum(fix["id"] in REPLACES_PAGE for _found, fix in fixes)
	lost = (
		_("{0} of them replace the whole page, so earlier edits to it are lost.").format(replaced) + " "
		if replaced
		else ""
	)
	return "\n\n".join(
		[
			_("Apply the suggested fix to {0} open spot(s) of {1}:").format(
				len(spots), cards.quote(imp.import_title)
			),
			_fix_list(fixes),
			cost + lost + _("You can undo each change to the wiki from Done."),
		]
	)


SOURCE_DOCUMENT = {"type": "string", "description": "The document's id."}
SPOT = {"type": "string", "description": "The spot's id from list_review_spots or current_view."}

TOOLS = [
	Tool(
		name="list_review_spots",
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
		description=(  # nosemgrep
			"Apply one of the fixes on offer for a review spot, the same as Apply fix in the tray. "
			"`reparse` reads the PDF page again with the vision model first: slow, and costs money. "
			"`retry_vision` reads every failed page again, and costs money too."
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
		card=_fix_card,
		background=_re_reads,
		mutates=True,
	),
	Tool(
		name="auto_fix_review_spots",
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
		card=_auto_fix_card,
		mutates=True,
	),
]

"""The review queue of one Source Document: detected issues minus settled ones, plus the
dashboard numbers. Built fresh on every read, so it never goes stale."""

from __future__ import annotations

import difflib
from functools import cached_property

from wikify.engine import settings, store
from wikify.engine.review import assist, rules
from wikify.engine.review.suggestions import ask_agent, suggestions_for

DIFF_CONTEXT = 2


class ReviewQueue:
	def __init__(self, source_document: str, import_name: str | None = None):
		self.source_document = source_document
		self.import_name = import_name
		self.pages = store.get_review_pages(source_document)
		self.sections = store.get_review_sections(source_document)
		self.decisions = store.get_review_decisions(source_document)
		self.detected = rules.detect(
			source_document,
			self.pages,
			self.sections,
			float(settings.get("escalate_threshold")),
			store.get_other_section_type(),
		)
		self._offered: dict[str, list[dict]] = {}

	def overview(self) -> dict:
		return {
			"summary": self.summary(),
			"issues": [self._listed(i) for i in self.open],
			"reviewed": self.reviewed(),
		}

	def detail(self, issue_id: str) -> dict | None:
		found = self.find(issue_id)
		if not found:
			return None
		section = self.section_of(found)
		current = section.content if section else None
		return {
			**found,
			"status": "open" if found in self.open else "settled",
			"suggestions": [
				{**public(s), "diff": diff(current, s["make"]()) if s["make"] else None}
				for s in self.suggestions(found)
			],
			"history": [undoable(d, self.content) for d in self.decisions if d.issue_id == issue_id],
			"content": current,
		}

	def find(self, issue_id: str) -> dict | None:
		return next((i for i in self.detected if i["id"] == issue_id), None)

	def suggestions(self, found: dict) -> list[dict]:
		if found["id"] not in self._offered:
			self._offered[found["id"]] = self._suggestions(found)
		return self._offered[found["id"]]

	def _suggestions(self, found: dict) -> list[dict]:
		section = self.section_of(found)
		offered = suggestions_for(found, self.row(found), section, self.taxonomy)
		proposal = section and assist.get_proposal(self.source_document, found["id"], section.content)
		if proposal:
			for option in offered:
				option["recommended"] = False
			offered.insert(0, ask_agent(proposal))
		return offered

	@cached_property
	def open(self) -> list[dict]:
		return [i for i in self.detected if not self._settled(i)]

	@cached_property
	def taxonomy(self) -> list[str]:
		return store.get_section_taxonomy()

	@cached_property
	def content(self) -> dict[str, str]:
		return {s.wiki_document: s.content for s in self.sections if s.wiki_document}

	def summary(self) -> dict:
		return {
			"pages": len(self.pages),
			"open": len(self.open),
			"blocks": sum(1 for i in self.open if i["severity"] == "blocks"),
			"reviewed": len(self.reviewed()),
			"fixable": len(self.fixable()),
		}

	def fixable(self) -> list[dict]:
		"""Open spots whose suggested fix Fix all can run: it edits the wiki, sets a value
		that needs no choice, or re-reads the page first."""
		from wikify.engine.review.actions import ACTIONS

		spots = []
		for found in self.open:
			option = self.recommended(found)
			if option and (
				option["make"]
				or option["id"] == "reparse"
				or (option["id"] in ACTIONS and not option["options"])
			):
				spots.append(found)
		return spots

	def recommended(self, found: dict) -> dict | None:
		return next((s for s in self.suggestions(found) if s["recommended"]), None)

	def reviewed(self) -> list[dict]:
		"""The latest decision per settled issue, newest first."""
		open_ids = {i["id"] for i in self.open}
		detected = {i["id"]: i for i in self.detected}
		latest: dict[str, dict] = {}
		for decision in self.decisions:
			if decision.issue_id in open_ids or decision.issue_id in latest:
				continue
			found = detected.get(decision.issue_id)
			latest[decision.issue_id] = {
				**undoable(decision, self.content),
				"exists": bool(found),
				"changed": bool(
					found and decision.fingerprint and found["fingerprint"] != decision.fingerprint
				),
			}
		return list(latest.values())

	def _settled(self, found: dict) -> bool:
		"""A page score never moves after the wiki is edited, so any decision closes a page
		issue. Other issues stay closed only while their content matches the decision."""
		for decision in self.decisions:
			if decision.issue_id != found["id"] or not decision.fingerprint:
				continue
			if found["target"]["doctype"] == "Source Page" or decision.fingerprint == found["fingerprint"]:
				return True
		return False

	def _listed(self, found: dict) -> dict:
		recommended = self.recommended(found)
		return {**found, "suggested": recommended["label"] if recommended else None}

	def row(self, found: dict) -> dict | None:
		rows = {"Source Page": self.pages, "Source Section": self.sections}.get(
			found["target"]["doctype"], []
		)
		return next((r for r in rows if r.name == found["target"]["name"]), None)

	def section_of(self, found: dict) -> dict | None:
		"""The section whose wiki page holds the issue."""
		wiki_document = found["target"].get("wiki_document")
		return next((s for s in self.sections if wiki_document and s.wiki_document == wiki_document), None)


def public(option: dict) -> dict:
	return {key: value for key, value in option.items() if key != "make"}


def undoable(decision: dict, content: dict[str, str]) -> dict:
	"""The decision without its stored content, plus whether Undo can still restore it."""
	after = decision.get("content_after")
	row = {key: value for key, value in decision.items() if key != "content_after"}
	row["can_undo"] = bool(
		decision.action == "applied"
		and after is not None
		and decision.wiki_document
		and content.get(decision.wiki_document) == after
	)
	return row


def diff(before: str | None, after: str) -> list[dict]:
	"""Changed lines with a little context, as `{kind, text}` rows: `add`, `remove`,
	`same`, or `gap` between hunks."""
	rows = []
	lines = difflib.unified_diff((before or "").splitlines(), after.splitlines(), lineterm="", n=DIFF_CONTEXT)
	for line in list(lines)[2:]:
		if line.startswith("@@"):
			rows.append({"kind": "gap", "text": ""})
		else:
			kind = {"+": "add", "-": "remove"}.get(line[:1], "same")
			rows.append({"kind": kind, "text": line[1:]})
	return rows[1:] if rows and rows[0]["kind"] == "gap" else rows

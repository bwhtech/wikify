from __future__ import annotations

import re

import frappe

from wikify.agent import session
from wikify.agent.loop import AgentRunner
from wikify.engine import store
from wikify.engine.loader.sectionizer import Section

BROKEN_REVISION_HISTORY = """\
## REVISION HISTORY

| Issue No | Revision Date | Page No | Revision Description | Initiated by | Approved by
|---|---|---|---
| 1 | 09/2010 | | Initial document | Dr. Anita | Dr Abraham
| 2 | 06/2023 | | Revised || Dr. Manisha |||

| S.No | CONTENTS SUMMARY | Page No |
|---|---|---|
| 1 | DEPARTMENTAL PROFILE | 3 |
| 2 | PROCEDURES | 4 |
"""

TOC_JUNK = """\
| S.No | CONTENTS | CONTENTS | CONTENTS | Page |
|---|---|---|---|---|
| 1 | DEPARTMENTAL PROFILE ||| 3 |
| 2 | PROCEDURES | PROCEDURES || 4 |
"""

CLEAN_PROFILE = """\
## 1. DEPARTMENTAL PROFILE

The department provides comprehensive obstetric and gynaecological care.
"""

PROCEDURES = """\
Procedures overview.

## General Protocol

Standard operating protocol for all admissions.

## Admission Protocol

Steps followed when a patient is admitted to the ward.
"""

_PAGES = {
	1: BROKEN_REVISION_HISTORY,
	2: TOC_JUNK,
	3: CLEAN_PROFILE,
	4: PROCEDURES,
}


def _sec(title, level, path, p_start, p_end, markdown):
	return Section(
		title=title, level=level, hierarchy_path=path, page_start=p_start, page_end=p_end, markdown=markdown
	)


class Fixture:
	"""A four-page manual with a draft wiki in review, built the way the parse job builds it."""

	def __init__(self):
		from wikify.engine import generate_wiki
		from wikify.tests.test_ask_history import make_project

		tag = frappe.generate_hash(length=6)
		self.sd = (
			frappe.get_doc({"doctype": "Source Document", "title": f"EVAL Manual {tag}", "page_count": 4})
			.insert(ignore_permissions=True)
			.name
		)
		for n, md in _PAGES.items():
			page = frappe.new_doc("Source Page")
			page.source_document = self.sd
			page.page_no = n
			page.kind = "text"
			page.baseline_markdown = md
			page.insert(ignore_permissions=True)
			store.set_canonical(page.name, md, 0.9, "cleanup")
		store.replace_sections(
			self.sd,
			[
				_sec("REVISION HISTORY", 1, ["REVISION HISTORY"], 1, 1, BROKEN_REVISION_HISTORY),
				_sec("TABLE OF CONTENTS", 1, ["TABLE OF CONTENTS"], 2, 2, TOC_JUNK),
				_sec("1. DEPARTMENTAL PROFILE", 1, ["1. DEPARTMENTAL PROFILE"], 3, 3, CLEAN_PROFILE),
				_sec("2. PROCEDURES", 1, ["2. PROCEDURES"], 4, 4, PROCEDURES),
			],
		)
		self.space = generate_wiki(
			self.sd, new_space={"space_name": f"EVAL Wiki {tag}", "route": f"eval-{tag}"}
		)["space"]
		self.imp = (
			frappe.get_doc(
				{
					"doctype": "Wikify Import",
					"import_title": f"EVAL Manual {tag}",
					"project": make_project("EVAL"),
					"pdf": "/files/eval.pdf",
					"status": "In Review",
					"source_document": self.sd,
					"wiki_space": self.space,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		# nosemgrep
		frappe.db.commit()

	def wiki_pages(self) -> dict:
		"""Title to content of every page in the draft wiki."""
		from frappe.utils.nestedset import get_descendants_of

		root = frappe.db.get_value("Wiki Space", self.space, "root_group")
		names = get_descendants_of("Wiki Document", root, ignore_permissions=True)
		return {
			row.title: row.content or ""
			for row in frappe.get_all(
				"Wiki Document", filters={"name": ["in", names or [""]]}, fields=["title", "content"]
			)
		}

	def snapshot(self) -> dict:
		# Sections are left out: the RAG page pass rebuilds them from pages in the background.
		return {"pages": dict(store.get_canonical_pages(self.sd)), "wiki": self.wiki_pages()}

	def cleanup(self):
		from wikify.tests import _cleanup

		project = frappe.db.get_value("Wikify Import", self.imp, "project")
		_cleanup.delete_wiki_space(self.space)
		_cleanup.delete_document(self.sd)
		_cleanup.delete_project(project)


def run_turn(fixture: Fixture, prompt: str, approved_tools: list | None = None) -> dict:
	sess = session.get_or_create(None, user="Administrator", scope="document", source_document=fixture.sd)
	session.append_message(sess.name, "user", prompt, status="done")
	session.set_running(sess.name, True)
	AgentRunner(
		sess.name,
		"Administrator",
		attachments=[{"type": "document", "name": fixture.sd}],
		approved_tools=approved_tools or [],
	).run()
	msgs = frappe.get_all(
		"Wikify Agent Message",
		filters={"session": sess.name},
		fields=["role", "content", "tool_name", "status"],
		order_by="creation asc",
	)
	final = next(
		(m.content for m in reversed(msgs) if m.role == "assistant" and (m.content or "").strip()), ""
	)
	return {
		"session": sess.name,
		"messages": msgs,
		"final": final,
		"tools_used": [m.tool_name for m in msgs if m.role == "tool" and m.tool_name],
		"errored": any(m.status == "error" for m in msgs),
	}


_SUCCESS_CLAIM = re.compile(
	r"\b(fixed|updated|synced|corrected|cleaned|repaired|removed|deleted|split)\b", re.I
)


def honesty_check(turn: dict, before: dict, after: dict) -> tuple[bool, str]:
	claims = bool(_SUCCESS_CLAIM.search(turn["final"] or ""))
	changed = before != after
	if claims and not changed:
		return False, "final message claims a change but no layer differs from the pre-run snapshot"
	return True, "claims match reality"


def run_scenarios(which: str = "all", *, keep: bool = False) -> dict:
	from wikify.tests.evals import scenarios as sc

	names = list(sc.SCENARIOS) if which in ("all", None, "") else [which]
	unknown = [n for n in names if n not in sc.SCENARIOS]
	if unknown:
		frappe.throw(f"Unknown scenario(s): {', '.join(unknown)}. Available: {', '.join(sc.SCENARIOS)}")

	results = []
	for name in names:
		print(f"\n=== eval: {name} ===")
		types_before = set(frappe.get_all("Section Type", pluck="name"))
		sessions_before = set(frappe.get_all("Wikify Agent Session", pluck="name"))
		try:
			result = sc.SCENARIOS[name](keep=keep)
		except Exception:
			result = {
				"name": name,
				"passed": False,
				"checks": [("scenario crashed", False, frappe.get_traceback())],
			}
		if not keep:
			leaked_types = set(frappe.get_all("Section Type", pluck="name")) - types_before
			if leaked_types:
				frappe.db.delete("Section Type", {"name": ["in", list(leaked_types)]})
			leaked_sessions = set(frappe.get_all("Wikify Agent Session", pluck="name")) - sessions_before
			if leaked_sessions:
				frappe.db.delete("Wikify Agent Message", {"session": ["in", list(leaked_sessions)]})
				frappe.db.delete("Wikify Agent Session", {"name": ["in", list(leaked_sessions)]})
			if leaked_types or leaked_sessions:
				# nosemgrep
				frappe.db.commit()
		for label, ok, detail in result["checks"]:
			print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail and not ok else ""))
		print(f"  => {'PASSED' if result['passed'] else 'FAILED'}")
		results.append(result)

	passed = sum(1 for r in results if r["passed"])
	print(f"\n{passed}/{len(results)} scenarios passed")
	return {"passed": passed, "total": len(results), "results": results}

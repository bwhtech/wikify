from __future__ import annotations

from textwrap import shorten

import frappe
from frappe.query_builder.functions import IfNull
from frappe.utils import time_diff_in_seconds
from frappe.utils.file_manager import get_content_hash, save_file
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_random

from wikify import source_pdf
from wikify.engine import pdf_utils
from wikify.engine.verify.harness import get_verdict


def create_document(
	title: str,
	import_name: str | None = None,
	pdf_url: str | None = None,
	parser: str | None = None,
	project: str | None = None,
) -> str:
	doc = frappe.new_doc("Source Document")
	doc.title = title
	doc.set("import", import_name)
	doc.project = project
	doc.pdf = pdf_url
	doc.parser_used = parser
	doc.status = "Parsed"
	doc.insert(ignore_permissions=True)
	return doc.name


def add_page(
	source_document: str,
	page_no: int,
	kind: str,
	png_bytes: bytes,
	baseline_markdown: str,
) -> str:
	page = frappe.new_doc("Source Page")
	page.source_document = source_document
	page.page_no = page_no
	page.kind = kind
	page.baseline_markdown = baseline_markdown
	page.image_width, page.image_height = pdf_utils.png_size(png_bytes)
	page.insert(ignore_permissions=True)

	file_doc = save_file(
		f"page-{page_no:04d}.png",
		png_bytes,
		"Source Page",
		page.name,
		df="image",
		is_private=1,
	)
	page.db_set("image", file_doc.file_url)
	return page.name


def set_baseline_markdown(page_name: str, markdown: str) -> None:
	frappe.db.set_value("Source Page", page_name, "baseline_markdown", markdown)


def set_page_count(source_document: str, count: int) -> None:
	frappe.db.set_value("Source Document", source_document, "page_count", count)


def get_page_count(source_document: str) -> int | None:
	return frappe.db.get_value("Source Document", source_document, "page_count")


def set_page_scores(page_name: str, score) -> None:
	values = {
		"text_recall": score.text_recall,
		"extra_ratio": score.extra_ratio,
		"composite": score.composite,
		"verdict": score.verdict,
		"notes": "; ".join(score.notes) if score.notes else None,
	}
	if score.table_score is not None:
		values["table_score"] = score.table_score
	if score.judge_score is not None:
		values["judge_score"] = score.judge_score
	frappe.db.set_value("Source Page", page_name, values)


def set_mean_score(source_document: str, mean: float | None) -> None:
	frappe.db.set_value("Source Document", source_document, "mean_score", mean)


def cost_of(metrics: list[dict]) -> float:
	return sum(m["cost"] for m in metrics if m.get("cost"))


def add_page_cost(page_name: str, metrics: list[dict]) -> float:
	cost = cost_of(metrics)
	add_cost("Source Page", page_name, cost)
	return cost


def add_document_cost(source_document: str, cost: float) -> None:
	add_cost("Source Document", source_document, cost)


def add_cost(doctype: str, name: str, cost: float) -> None:
	if cost:
		total = IfNull(frappe.qb.DocType(doctype).llm_cost, 0) + round(cost, 6)
		frappe.db.set_value(doctype, name, "llm_cost", total, update_modified=False)


def get_finished_documents(limit: int) -> list[dict]:
	"""Pages, AI cost and run time of the newest documents that AI work was paid for. `seconds` is
	None for a run that continued an earlier one, because it did only a part of the work."""
	imp, document = frappe.qb.DocType("Wikify Import"), frappe.qb.DocType("Source Document")
	rows = (
		frappe.qb.from_(imp)
		.join(document)
		.on(document.name == imp.source_document)
		.select(imp.name, imp.started_at, imp.completed_at, document.page_count, document.llm_cost)
		.where(imp.completed_at.isnotnull() & (document.page_count > 0) & (document.llm_cost > 0))
		.orderby(imp.completed_at, order=frappe.qb.desc)
		.limit(limit)
		.run(as_dict=True)
	)
	continued = were_imports_continued([row.name for row in rows])
	return [
		{
			"pages": row.page_count,
			"cost": row.llm_cost,
			"seconds": time_diff_in_seconds(row.completed_at, row.started_at)
			if row.started_at and not continued[row.name]
			else None,
		}
		for row in rows
		if row.name in continued
	]


def were_imports_continued(names: list[str]) -> dict[str, bool]:
	"""An import without a start event is left out. It is older than the draft wiki: its
	`completed_at` can be from after the review, days later, and its cost can lack the pages."""
	starts = frappe.get_all(
		"Import Log Entry",
		filters={"import": ["in", names or [""]], "details": ["like", '%"event": "parse.start"%']},
		fields=["import", "details"],
	)
	continued = {start["import"]: False for start in starts}
	for start in starts:
		continued[start["import"]] |= bool(frappe.parse_json(start.details).get("resumed"))
	return continued


def get_page_states(source_document: str) -> list[dict]:
	"""Every page's status fields without its text, for counting and picking pages."""
	return frappe.get_all(
		"Source Page",
		filters={"source_document": source_document},
		fields=[
			"name",
			"page_no",
			"image",
			"verdict",
			"composite",
			"canonical_source",
			"remediation_method",
			"remediation_notes",
		],
		order_by="page_no asc",
	)


def get_pages(source_document: str) -> list[dict]:
	return frappe.get_all(
		"Source Page",
		filters={"source_document": source_document},
		fields=[
			"name",
			"page_no",
			"kind",
			"baseline_markdown",
			"verdict",
			"composite",
			"image",
			"canonical_markdown",
			"canonical_composite",
			"canonical_source",
			"remediation_method",
			"remediation_adopted",
			"remediation_markdown",
			"remediation_composite",
			"remediation_notes",
		],
		order_by="page_no asc",
	)


def delete_page(page_name: str) -> None:
	files = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Source Page", "attached_to_name": page_name},
		pluck="name",
	)
	frappe.db.delete("Source Page", {"name": page_name})
	for file_name in files:
		frappe.delete_doc("File", file_name, ignore_permissions=True)


def set_remediation(
	page_name: str,
	method: str,
	markdown: str,
	score,
	adopted: bool,
	notes: str | None = None,
) -> None:
	frappe.db.set_value(
		"Source Page",
		page_name,
		{
			"remediation_method": method,
			"remediation_markdown": markdown,
			"remediation_composite": score.composite,
			"remediation_adopted": 1 if adopted else 0,
			"remediation_notes": notes,
		},
	)


def set_canonical(page_name: str, markdown: str, composite: float | None, source: str) -> None:
	values = {"canonical_markdown": markdown, "canonical_source": source}
	if composite is not None:
		values["canonical_composite"] = composite
		values["verdict"] = get_verdict(composite)
	frappe.db.set_value("Source Page", page_name, values)
	invalidate_page(page_name)


def set_remediation_adopted(page_name: str, adopted: bool) -> None:
	frappe.db.set_value("Source Page", page_name, "remediation_adopted", 1 if adopted else 0)


def set_page_preview(
	page_name: str, markdown: str, composite: float | None, notes: str | None, instruction: str
) -> None:
	frappe.db.set_value(
		"Source Page",
		page_name,
		{
			"preview_markdown": markdown,
			"preview_composite": composite,
			"preview_notes": notes,
			"preview_instruction": instruction or None,
		},
	)


def set_canonical_mean(source_document: str, mean: float | None) -> None:
	frappe.db.set_value("Source Document", source_document, "canonical_mean", mean)


def get_page_image(page_name: str) -> str | None:
	return frappe.db.get_value("Source Page", page_name, "image")


def get_import_pdf_path(source_document: str) -> str | None:
	import_name = frappe.db.get_value("Wikify Import", {"source_document": source_document})
	file = import_name and source_pdf.find_import_file(import_name)
	return file.get_full_path() if file else None


def get_page(source_document: str, page_no: int) -> dict | None:
	return frappe.db.get_value(
		"Source Page",
		{"source_document": source_document, "page_no": page_no},
		["name", "kind", "baseline_markdown", "canonical_markdown"],
		as_dict=True,
	)


def save_figure_file(page_name: str, page_no: int, content: bytes, extension: str):
	existing = frappe.db.get_value(
		"File",
		{
			"attached_to_doctype": "Source Page",
			"attached_to_name": page_name,
			"content_hash": get_content_hash(content),
		},
		"name",
	)
	if existing:
		return frappe.get_doc("File", existing)
	return save_file(
		f"page-{page_no:04d}-figure.{extension}", content, "Source Page", page_name, is_private=1
	)


def effective_composite(page: dict) -> float | None:
	comp = page.get("canonical_composite")
	if comp is not None and (page.get("canonical_source") or comp):
		return comp
	return page.get("composite")


def get_canonical_composites(source_document: str) -> list[float | None]:
	rows = frappe.get_all(
		"Source Page",
		filters={"source_document": source_document},
		fields=["canonical_source", "canonical_composite", "composite"],
		order_by="page_no asc",
	)
	return [effective_composite(r) for r in rows]


def set_canonical_markdown(page_name: str, markdown: str, keep_audit: bool = False) -> None:
	values = {"canonical_markdown": markdown}
	if not keep_audit:
		values.update({"canonical_composite": 0, "verdict": ""})
	frappe.db.set_value("Source Page", page_name, values)
	invalidate_page(page_name)


def invalidate_page(page_name: str) -> None:
	from wikify.rag import events

	events.page_content_changed(page_name)


def get_finalize_pages(source_document: str) -> list[dict]:
	pages = frappe.get_all(
		"Source Page",
		filters={"source_document": source_document},
		fields=["name", "page_no", "canonical_markdown", "baseline_markdown"],
		order_by="page_no asc",
	)
	for p in pages:
		p["markdown"] = p["canonical_markdown"] or p["baseline_markdown"] or ""
	return pages


def get_canonical_pages(source_document: str) -> list[tuple[int, str]]:
	pages = frappe.get_all(
		"Source Page",
		filters={"source_document": source_document},
		fields=["page_no", "canonical_markdown", "baseline_markdown"],
		order_by="page_no asc",
	)
	return [(p["page_no"], p["canonical_markdown"] or p["baseline_markdown"] or "") for p in pages]


def get_section_span(name: str) -> dict | None:
	return frappe.db.get_value(
		"Source Section",
		name,
		["name", "source_document", "title", "page_start", "page_end", "lft", "rgt", "wiki_document"],
		as_dict=True,
	)


def get_section_spans(source_document: str) -> list[dict]:
	return frappe.get_all(
		"Source Section",
		filters={"source_document": source_document},
		fields=["name", "title", "page_start", "page_end", "lft", "rgt", "is_group", "wiki_document"],
		order_by="lft asc",
	)


def lint_json(markdown: str) -> str | None:
	import json

	from wikify.engine.lint import lint_markdown

	try:
		issues = lint_markdown(markdown or "")
	except Exception:
		frappe.log_error(title="wikify: markdown lint failed")
		return None
	return json.dumps(issues) if issues else None


def lint_count(lint_issues: str | None) -> int:
	import json

	try:
		return len(json.loads(lint_issues)) if lint_issues else 0
	except Exception:
		return 0


def set_section_markdown(
	name: str, markdown: str, *, update_modified: bool = True, extra_values: dict | None = None
) -> None:
	from wikify.engine.refs import extract_references
	from wikify.rag import events

	values = {"markdown": markdown, "lint_issues": lint_json(markdown), **(extra_values or {})}
	frappe.db.set_value("Source Section", name, values, update_modified=update_modified)
	extract_references(frappe.db.get_value("Source Section", name, "source_document"), [name])
	events.section_content_changed([name])


def count_top_sections(source_document: str) -> int:
	return frappe.db.count(
		"Source Section", {"source_document": source_document, "parent_source_section": ("is", "not set")}
	)


def resolve_parent_indexes(sections) -> list[int | None]:
	open_sections: list[tuple[int, int]] = []
	parent_indexes: list[int | None] = []
	for index, section in enumerate(sections):
		depth = len(section.hierarchy_path)
		while open_sections and open_sections[-1][0] >= depth:
			open_sections.pop()
		parent = open_sections[-1] if open_sections else None
		parent_indexes.append(parent[1] if parent and parent[0] == depth - 1 else None)
		open_sections.append((depth, index))
	return parent_indexes


@retry(
	retry=retry_if_exception_type(frappe.QueryDeadlockError),
	stop=stop_after_attempt(3),
	wait=wait_random(0, 1),
	reraise=True,
)
def replace_sections(source_document: str, sections) -> int:
	from wikify.rag import events

	parent_indexes = resolve_parent_indexes(sections)
	group_indexes = {index for index in parent_indexes if index is not None}
	names: list[str] = []
	suspended_by_caller = events.indexing_suspended()
	save_point = f"wikify_replace_sections_{frappe.generate_hash(length=8)}"
	frappe.db.savepoint(save_point)
	with events.suspended_indexing():
		try:
			old_sections = frappe.get_all(
				"Source Section", filters={"source_document": source_document}, pluck="name"
			)
			if old_sections:
				frappe.db.delete(
					"Wikify Category Link",
					{"parenttype": "Source Section", "parent": ["in", old_sections]},
				)
			frappe.db.delete("Source Section", {"source_document": source_document})
			for idx, sec in enumerate(sections):
				parent_index = parent_indexes[idx]
				doc = frappe.new_doc("Source Section")
				doc.source_document = source_document
				doc.parent_source_section = None if parent_index is None else names[parent_index]
				doc.is_group = 1 if idx in group_indexes else 0
				doc.title = sec.title
				doc.level = sec.level
				doc.hierarchy_path = " > ".join(sec.hierarchy_path)
				doc.page_start = sec.page_start
				doc.page_end = sec.page_end
				doc.sort_order = idx
				doc.markdown = sec.markdown
				doc.insert(ignore_permissions=True)
				names.append(doc.name)
		except frappe.QueryDeadlockError:
			# A deadlock already rolled back the whole transaction, so the savepoint is gone too.
			frappe.db.rollback()
			raise
		except Exception:
			frappe.db.rollback(save_point=save_point)
			raise
	frappe.db.release_savepoint(save_point)

	project = (
		None if suspended_by_caller else frappe.db.get_value("Source Document", source_document, "project")
	)
	if project:
		events.queue_project_rebuild(project)

	from wikify.engine.refs import extract_references

	extract_references(source_document)
	return len(sections)


def get_sections_to_tag(source_document: str) -> list[dict]:
	"""Content-bearing sections of a document (leaves and groups with their own body),
	in reading order."""
	rows = frappe.get_all(
		"Source Section",
		filters={"source_document": source_document},
		fields=["name", "title", "hierarchy_path", "markdown", "is_group"],
		order_by="lft asc",
	)
	return [row for row in rows if not row.is_group or (row.markdown or "").strip()]


def get_tagged_section_names(section_names: list[str], filter_name: str) -> set[str]:
	if not section_names:
		return set()
	return set(
		frappe.get_all(
			"Wikify Category Link",
			filters={
				"parenttype": "Source Section",
				"parent": ["in", section_names],
				"filter": filter_name,
			},
			pluck="parent",
		)
	)


def get_sections_for_wiki(source_document: str) -> list[dict]:
	return frappe.get_all(
		"Source Section",
		filters={"source_document": source_document},
		fields=[
			"name",
			"parent_source_section",
			"title",
			"is_group",
			"markdown",
			"page_start",
			"page_end",
			"sort_order",
			"include_in_wiki",
			"wiki_document",
			"lint_issues",
		],
		order_by="lft asc",
	)


def set_section_wiki_document(name: str, wiki_document: str | None) -> None:
	frappe.db.set_value("Source Section", name, "wiki_document", wiki_document, update_modified=False)


def set_document_wiki(
	source_document: str, wiki_space: str, wiki_root_group: str, status: str | None = None
) -> None:
	values = {"wiki_space": wiki_space, "wiki_root_group": wiki_root_group}
	if status:
		values["status"] = status
	frappe.db.set_value("Source Document", source_document, values)


def get_section_bodies(source_document: str, names: list[str] | None = None) -> list[dict]:
	filters: dict = {"source_document": source_document}
	if names is not None:
		filters["name"] = ["in", names]
	return frappe.get_all("Source Section", filters=filters, fields=["name", "markdown"], order_by="lft asc")


def replace_references(
	source_document: str, rows: list[dict], from_sections: list[str] | None = None
) -> None:
	filters: dict = {"source_document": source_document}
	if from_sections is not None:
		filters["from_section"] = ["in", from_sections]
	frappe.db.delete("Section Reference", filters)
	for row in rows:
		doc = frappe.new_doc("Section Reference")
		doc.update(row)
		doc.insert(ignore_permissions=True)


REVIEW_PAGE_FIELDS = [
	"name",
	"page_no",
	"kind",
	"image",
	"composite",
	"canonical_composite",
	"canonical_source",
	"canonical_markdown",
	"baseline_markdown",
	"notes",
	"text_recall",
	"extra_ratio",
	"table_score",
	"judge_score",
	"remediation_method",
	"remediation_markdown",
	"remediation_composite",
	"remediation_notes",
	"remediation_adopted",
	"preview_markdown",
	"preview_composite",
	"preview_notes",
	"preview_instruction",
]


def get_review_pages(source_document: str) -> list[dict]:
	return frappe.get_all(
		"Source Page",
		filters={"source_document": source_document},
		fields=REVIEW_PAGE_FIELDS,
		order_by="page_no asc",
	)


def get_review_sections(source_document: str) -> list[dict]:
	"""Sections with `wiki_document` and `content` set to the wiki page showing their text."""
	sections = frappe.get_all(
		"Source Section",
		filters={"source_document": source_document},
		fields=[
			"name",
			"source_document",
			"title",
			"page_start",
			"page_end",
			"is_group",
			"include_in_wiki",
			"markdown",
			"wiki_document",
		],
		order_by="lft asc",
	)
	pages = wiki_content_pages(sections)
	content = get_wiki_contents(list(pages.values()))
	for section in sections:
		page = pages.get(section.name)
		section.wiki_document = page if page in content else None
		section.content = content.get(page, "")
	return sections


def get_wiki_contents(wiki_documents: list[str]) -> dict[str, str]:
	docs = frappe.get_all(
		"Wiki Document", filters={"name": ["in", wiki_documents or [""]]}, fields=["name", "content"]
	)
	return {doc.name: doc.content or "" for doc in docs}


def wiki_content_pages(sections: list[dict]) -> dict[str, str]:
	"""Section name to the Wiki Document that shows its text. A group with its own body
	shows it on an Overview child page, whose route ends in the section name."""
	own_body = {
		s.wiki_document: s.name
		for s in sections
		if s.wiki_document and s.is_group and (s.markdown or "").strip()
	}
	overviews = frappe.get_all(
		"Wiki Document",
		filters={"parent_wiki_document": ["in", list(own_body) or [""]], "is_group": 0},
		fields=["name", "parent_wiki_document", "route"],
	)
	pages = {s.name: s.wiki_document for s in sections if s.wiki_document}
	for doc in overviews:
		section = own_body[doc.parent_wiki_document]
		if doc.route.endswith(f"-{section}"):
			pages[section] = doc.name
	return pages


def set_wiki_content(wiki_document: str, content: str) -> str:
	"""Write the page and return the content as stored. A full save, so the Wiki app
	drops its rendered-content cache for the page."""
	doc = frappe.get_doc("Wiki Document", wiki_document)
	doc.content = content
	doc.save(ignore_permissions=True)
	return doc.content


def set_wiki_title(wiki_document: str, title: str) -> tuple[str, str]:
	"""Rename the page and return its old title and the new one as stored. Its route stays, so
	links to it keep working."""
	doc = frappe.get_doc("Wiki Document", wiki_document)
	old, doc.title = doc.title, title
	doc.save(ignore_permissions=True)
	return old, doc.title


def get_review_decisions(source_document: str) -> list[dict]:
	return frappe.get_all(
		"Wikify Review Decision",
		filters={"source_document": source_document},
		fields=[
			"name",
			"issue_id",
			"issue_code",
			"issue_title",
			"target_doctype",
			"target_name",
			"fingerprint",
			"action",
			"suggestion",
			"instruction",
			"outcome",
			"wiki_document",
			"content_after",
			"chat",
			"owner",
			"creation",
		],
		order_by="creation desc",
	)


def add_review_decision(source_document: str, issue: dict, action: str, **values) -> str:
	decision = frappe.get_doc(
		{
			"doctype": "Wikify Review Decision",
			"source_document": source_document,
			"issue_id": issue["id"],
			"issue_code": issue["code"],
			"issue_title": shorten(issue["title"], width=frappe.db.VARCHAR_LEN, placeholder="…"),
			"target_doctype": issue["target"]["doctype"],
			"target_name": issue["target"]["name"],
			"fingerprint": issue["fingerprint"],
			"action": action,
			"chat": frappe.flags.wikify_chat,
			**values,
		}
	).insert(ignore_permissions=True)
	return decision.name


def reopen_decisions(source_document: str, issue_id: str) -> None:
	"""Drop "fine as is" and unpin applied fixes; the applied ones stay as history."""
	filters = {"source_document": source_document, "issue_id": issue_id}
	frappe.db.delete("Wikify Review Decision", {**filters, "action": "accepted"})
	frappe.db.set_value("Wikify Review Decision", {**filters, "action": "applied"}, "fingerprint", "")

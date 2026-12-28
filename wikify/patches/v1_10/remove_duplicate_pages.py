import frappe
from frappe.model.rename_doc import rename_dynamic_links, update_attachments
from frappe.query_builder.functions import Count

from wikify.engine import is_page_parsed
from wikify.wikify.doctype.source_page.source_page import on_doctype_update


def execute() -> None:
	"""Merge the rows of a page into the most complete one. The others stay in Deleted Document."""
	# The patch runs before the sync, so an old site can lack these tables and `llm_cost`.
	if not frappe.db.table_exists("Source Page"):
		return
	for source_document, page_no in find_duplicates():
		merge_pages(source_document, page_no)
	on_doctype_update()


def find_duplicates() -> list[tuple[str, int]]:
	page = frappe.qb.DocType("Source Page")
	return (
		frappe.qb.from_(page)
		.select(page.source_document, page.page_no)
		.where(page.source_document.isnotnull())
		.groupby(page.source_document, page.page_no)
		.having(Count("*") > 1)
	).run()


def merge_pages(source_document: str, page_no: int) -> None:
	pages = frappe.get_all(
		"Source Page", filters={"source_document": source_document, "page_no": page_no}, fields=["*"]
	)
	kept, *extra = sorted(pages, key=completeness, reverse=True)
	for page in extra:
		if frappe.db.table_exists("Wikify Review Decision"):
			move_review_decisions(page.name, kept.name)
		rename_dynamic_links("Source Page", page.name, kept.name)
		update_attachments("Source Page", page.name, kept.name)
		frappe.delete_doc("Source Page", page.name, force=True)
	if frappe.db.has_column("Source Page", "llm_cost"):
		cost = sum(page.llm_cost or 0 for page in pages)
		frappe.db.set_value("Source Page", kept.name, "llm_cost", cost, update_modified=False)


def completeness(page: dict) -> tuple:
	return (
		is_page_parsed(page),
		bool(page.remediation_method),
		bool(page.canonical_markdown),
		page.modified,
	)


def move_review_decisions(old_page: str, new_page: str) -> None:
	"""The id of an issue holds the name of its page. `rename_dynamic_links` moves the links."""
	filters = {"target_doctype": "Source Page", "target_name": old_page}
	for decision in frappe.get_all("Wikify Review Decision", filters=filters, fields=["name", "issue_id"]):
		issue_id = decision.issue_id.replace(old_page, new_page)
		frappe.db.set_value(
			"Wikify Review Decision", decision.name, "issue_id", issue_id, update_modified=False
		)

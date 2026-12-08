import frappe

from wikify.engine import store
from wikify.engine.review.rules import fingerprint

DROPPED_DOCTYPES = ("Section Type", "Wikify Ask Message", "Wikify Ask Session")
TYPE_ISSUES = ("section_other_type", "doc_unclassified")


def execute():
	if frappe.db.has_column("Source Section", "section_type"):
		keep_settled_lint_decisions()
		frappe.db.sql_ddl("ALTER TABLE `tabSource Section` DROP COLUMN `section_type`")
	frappe.db.delete("Wikify Review Decision", {"issue_code": ["in", TYPE_ISSUES]})
	frappe.db.delete("Import Log Entry", {"stage": "classify"})
	for code in TYPE_ISSUES:
		frappe.db.delete("Import Log Entry", {"details": ["like", f'%"issue_id": "{code}:%']})
	# Message first: it links to Session.
	for doctype in DROPPED_DOCTYPES:
		frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
		frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `tab{doctype}`")
	rename_outline_model()


def keep_settled_lint_decisions():
	"""A section's fingerprint no longer includes its type, so re-key the decisions that
	still match, or their issues would open again."""
	decisions = frappe.get_all(
		"Wikify Review Decision",
		filters={"target_doctype": "Source Section", "fingerprint": ["is", "set"]},
		fields=["name", "source_document", "target_name", "fingerprint"],
	)
	section = frappe.qb.DocType("Source Section")
	for source_document in {d.source_document for d in decisions}:
		types = dict(
			frappe.qb.from_(section)
			.select(section.name, section.section_type)
			.where(section.source_document == source_document)
			.run()
		)
		content = {s.name: s.content for s in store.get_review_sections(source_document)}
		for decision in decisions:
			name = decision.target_name
			if decision.source_document != source_document or name not in content:
				continue
			if decision.fingerprint == fingerprint(content[name], types.get(name)):
				frappe.db.set_value(
					"Wikify Review Decision",
					decision.name,
					"fingerprint",
					fingerprint(content[name]),
					update_modified=False,
				)


def rename_outline_model():
	settings = "Wikify Settings"
	# not get_single_value: it throws on a field the DocType no longer has
	singles = frappe.qb.Table("tabSingles")
	model = (
		frappe.qb.from_(singles)
		.select(singles.value)
		.where((singles.doctype == settings) & (singles.field == "classifier_model"))
		.run(pluck=True)
	)
	if model and model[0]:
		frappe.db.set_single_value(settings, "outline_model", model[0])
	frappe.db.delete(
		"Singles", {"doctype": settings, "field": ["in", ["classifier_model", "classify_workers"]]}
	)

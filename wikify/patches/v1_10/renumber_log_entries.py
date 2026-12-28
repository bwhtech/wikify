import frappe

from wikify.wikify.doctype.import_log_entry.import_log_entry import on_doctype_update


def execute() -> None:
	"""Number the lines again, in the order the Activity tab shows them, where two share a number."""
	if not frappe.db.table_exists("Import Log Entry"):
		return
	imports = find_imports()
	if imports:
		renumber(imports)
		for name in imports:
			frappe.cache.delete_value(f"wikify_import_log_seq:{name}")
	on_doctype_update()


def find_imports() -> list[str]:
	return frappe.db.sql_list(
		"""select distinct `import` from (
			select `import` from `tabImport Log Entry`
			where `import` is not null
			group by `import`, idx_seq
			having count(*) > 1
		) as duplicates"""
	)


def renumber(imports: list[str]) -> None:
	frappe.db.sql(
		"""update `tabImport Log Entry` entry
		join (
			select name, row_number() over (partition by `import` order by creation, idx_seq, name) - 1 as seq
			from `tabImport Log Entry`
			where `import` in %(imports)s
		) as numbered on numbered.name = entry.name
		set entry.idx_seq = numbered.seq""",
		{"imports": imports},
	)

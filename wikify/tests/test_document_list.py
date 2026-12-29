# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import frappe
from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from wikify.api.imports import list_imports
from wikify.roles import WIKIFY_USER
from wikify.tests._projects import make_project, make_role_user


def make_import(project: str, title: str, status: str = "In Review", age: int = 0, **values) -> str:
	imp = frappe.get_doc(
		{"doctype": "Wikify Import", "import_title": title, "pdf": "/files/x.pdf", "project": project}
	).insert(ignore_permissions=True)
	modified = add_to_date(now_datetime(), minutes=-age)
	values = {"status": status, "modified": modified, **values}
	frappe.db.set_value("Wikify Import", imp.name, values, update_modified=False)
	return imp.name


class TestDocumentList(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.project = make_project()

	def titles(self, **options) -> list[str]:
		return [row.import_title for row in list_imports(self.project, **options)["rows"]]

	def test_a_limit_keeps_the_newest_and_the_total_counts_all(self):
		for age in range(3):
			make_import(self.project, f"Doc {age}", age=age)
		page = list_imports(self.project, limit=2)
		self.assertEqual([row.import_title for row in page["rows"]], ["Doc 0", "Doc 1"])
		self.assertEqual((page["total"], page["project_total"]), (3, 3))
		self.assertEqual(self.titles(limit=4), ["Doc 0", "Doc 1", "Doc 2"])
		# A GET request sends the limit as text.
		self.assertEqual(self.titles(limit="2"), ["Doc 0", "Doc 1"])

	def test_a_limit_of_zero_does_not_mean_every_document(self):
		make_import(self.project, "First")
		make_import(self.project, "Second", age=1)
		self.assertEqual(self.titles(limit=0), ["First"])

	def test_search_finds_a_document_below_the_limit(self):
		make_import(self.project, "Fee rules", age=9)
		make_import(self.project, "Hostel handbook")
		page = list_imports(self.project, search=" FEE ", limit=1)
		self.assertEqual([row.import_title for row in page["rows"]], ["Fee rules"])
		self.assertEqual((page["total"], page["project_total"]), (1, 2))

	def test_search_takes_wildcards_as_plain_text(self):
		for title in ("scan_01", "scan-01", "50% rebate", "500 rebates", r"a\b"):
			make_import(self.project, title)
		self.assertEqual(self.titles(search="scan_"), ["scan_01"])
		self.assertEqual(self.titles(search="50%"), ["50% rebate"])
		self.assertEqual(self.titles(search="\\"), [r"a\b"])

	def test_a_status_means_what_the_badge_says(self):
		make_import(self.project, "Waiting", "Processing", started_at=None)
		make_import(self.project, "Running", "Processing", started_at=now_datetime())
		for status in ("In Review", "Published", "Failed"):
			make_import(self.project, status, status, started_at=now_datetime())
		self.assertEqual(self.titles(status="Queued"), ["Waiting"])
		self.assertEqual(self.titles(status="Processing"), ["Running"])
		for status in ("In Review", "Published", "Failed"):
			self.assertEqual(self.titles(status=status), [status])

	def test_search_and_status_both_have_to_match(self):
		make_import(self.project, "Fee rules", "Failed")
		make_import(self.project, "Fee table", "Published")
		self.assertEqual(self.titles(search="fee", status="Failed"), ["Fee rules"])

	def test_an_unknown_status_is_an_error_and_not_an_empty_list(self):
		with self.assertRaises(frappe.ValidationError):
			list_imports(self.project, status="Parsed")

	def test_other_projects_stay_out_of_the_rows_and_the_totals(self):
		make_import(make_project("Other"), "Theirs")
		self.assertEqual(list_imports(self.project), {"rows": [], "total": 0, "project_total": 0})

	def test_a_hidden_project_is_an_error_and_not_an_empty_list(self):
		hidden = make_project("Hidden")
		make_import(hidden, "Secret")
		make_import(self.project, "Open")
		user = make_role_user("wikify-user", WIKIFY_USER)
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", user)
		self.addCleanup(frappe.set_user, "Administrator")
		add_user_permission("Wikify Project", self.project, user, ignore_permissions=True)
		frappe.set_user(user)
		self.assertEqual(self.titles(), ["Open"])
		with self.assertRaises(frappe.PermissionError):
			list_imports(hidden)

	def test_a_user_without_a_wikify_role_gets_nothing(self):
		frappe.set_user(make_role_user("no-role"))
		with self.assertRaises(frappe.PermissionError):
			list_imports(self.project)

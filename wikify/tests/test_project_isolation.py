# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""A user restricted to one project, against Frappe's generic document APIs."""

from __future__ import annotations

import frappe
from frappe import client
from frappe.permissions import (
	add_user_permission,
	clear_user_permissions_for_doctype,
	get_role_permissions,
)
from frappe.tests import IntegrationTestCase
from frappe.utils.file_manager import save_file

from wikify.api.permission import PROJECT_LINKS
from wikify.roles import WIKIFY_MANAGER, WIKIFY_USER
from wikify.tests._projects import make_project, make_role_user

EVERY_ROW = {"limit_page_length": 0, "pluck": "name"}


class TestProjectIsolation(IntegrationTestCase):
	def setUp(self):
		self.user = make_role_user("wikify-user", WIKIFY_USER)
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", self.user)
		self.addCleanup(frappe.set_user, "Administrator")
		self.project = make_project("Granted")
		self.own = make_records(self.project)
		self.hidden = make_records(make_project("Hidden"))

	def restrict(self, **options):
		add_user_permission("Wikify Project", self.project, self.user, ignore_permissions=True, **options)

	def assert_only_own_records(self):
		for doctype in PROJECT_LINKS:
			with self.subTest(doctype=doctype):
				listed = frappe.get_list(doctype, **EVERY_ROW)
				self.assertIn(self.own[doctype], listed)
				self.assertNotIn(self.hidden[doctype], listed)
				client.get(doctype, self.own[doctype])
				with self.assertRaises(frappe.PermissionError):
					client.get(doctype, self.hidden[doctype])

	def test_a_restricted_user_reads_only_their_project(self):
		self.restrict()
		frappe.set_user(self.user)
		self.assert_only_own_records()

	def test_records_follow_a_restriction_that_applies_to_the_project_alone(self):
		self.restrict(applicable_for="Wikify Project")
		frappe.set_user(self.user)
		self.assert_only_own_records()

	def test_page_images_follow_the_page(self):
		self.restrict()
		own, hidden = (
			save_file("page.png", b"image", "Source Page", records["Source Page"], is_private=1).name
			for records in (self.own, self.hidden)
		)
		self.assertTrue(frappe.has_permission("File", "read", own, self.user))
		self.assertFalse(frappe.has_permission("File", "read", hidden, self.user))

	def test_section_filter_values_follow_the_section(self):
		self.restrict()
		for records in (self.own, self.hidden):
			frappe.get_doc(
				{
					"doctype": "Wikify Category Link",
					"parenttype": "Source Section",
					"parentfield": "categories",
					"parent": records["Source Section"],
				}
			).db_insert()
		frappe.set_user(self.user)
		sections = client.get_list(
			"Wikify Category Link", fields=["parent"], parent="Source Section", limit_page_length=0
		)
		parents = {row.parent for row in sections}
		self.assertIn(self.own["Source Section"], parents)
		self.assertNotIn(self.hidden["Source Section"], parents)

	def test_a_manager_cannot_move_a_hidden_document_into_their_project(self):
		self.user = make_role_user("wikify-manager", WIKIFY_MANAGER)
		self.addCleanup(clear_user_permissions_for_doctype, "Wikify Project", self.user)
		self.addCleanup(frappe.set_user, "Administrator")
		self.restrict()
		frappe.set_user(self.user)
		with self.assertRaises(frappe.PermissionError):
			client.set_value("Wikify Import", self.hidden["Wikify Import"], "project", self.project)

	def test_an_unrestricted_user_reads_every_project(self):
		frappe.set_user(self.user)
		for doctype in PROJECT_LINKS:
			with self.subTest(doctype=doctype):
				listed = frappe.get_list(doctype, **EVERY_ROW)
				for records in (self.own, self.hidden):
					self.assertIn(records[doctype], listed)
					client.get(doctype, records[doctype])

	def test_a_document_without_a_project_stays_readable(self):
		without_project = make_records(None)
		self.restrict()
		frappe.set_user(self.user)
		for doctype in PROJECT_LINKS:
			with self.subTest(doctype=doctype):
				self.assertIn(without_project[doctype], frappe.get_list(doctype, **EVERY_ROW))
				client.get(doctype, without_project[doctype])

	def test_read_only_roles_cannot_export_print_email_or_report(self):
		manager = make_role_user("wikify-manager", WIKIFY_MANAGER)
		for user, doctypes in (
			(self.user, {*PROJECT_LINKS, "Wikify Project"}),
			(manager, set(PROJECT_LINKS) - {"Wikify Import"}),
		):
			for doctype in doctypes:
				with self.subTest(user=user, doctype=doctype):
					granted = get_role_permissions(doctype, user=user)
					self.assertTrue(granted["read"])
					for right in ("export", "print", "email", "report", "share"):
						self.assertFalse(granted[right], right)


def make_records(project: str | None) -> dict[str, str]:
	"""One record of each DocType in the project, by DocType."""
	records = {}

	def add(doctype: str, **values) -> str:
		doc = frappe.get_doc({"doctype": doctype, **values})
		records[doctype] = doc.insert(ignore_permissions=True, ignore_mandatory=True).name
		return records[doctype]

	document = add("Source Document", title="Isolation", project=project)
	add("Wikify Import", import_title="Isolation", project=project, source_document=document)
	add("Import Log Entry", **{"import": records["Wikify Import"], "message": "Parsed"})
	add("Source Page", source_document=document, page_no=1, baseline_markdown="Secret")
	section = add("Source Section", source_document=document, title="Isolation", markdown="Secret")
	add("Section Reference", source_document=document, from_section=section, to_section=section)
	add("Wikify Review Decision", source_document=document, issue_id="isolation", action="accepted")
	return records

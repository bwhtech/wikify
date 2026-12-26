# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
"""Integration tests for the Wikify Admin, Wikify Manager and Wikify User roles."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify import categories
from wikify.agent.context import describe_view
from wikify.agent.registry import build_default_registry, is_allowed
from wikify.agent.tools import documents as document_tools
from wikify.agent.tools import filters as filter_tools
from wikify.agent.tools import project as project_tools
from wikify.agent.tools import wiki as wiki_tools
from wikify.api import activity as activity_api
from wikify.api import categories as categories_api
from wikify.api import graph as graph_api
from wikify.api import home as home_api
from wikify.api import imports as imports_api
from wikify.api import palette as palette_api
from wikify.api import permission as permission_api
from wikify.api import projects as projects_api
from wikify.api import rag as rag_api
from wikify.api import review as review_api
from wikify.api import wiki as wiki_api
from wikify.engine import generate_wiki, store
from wikify.engine.loader.sectionizer import Section
from wikify.roles import WIKIFY_ADMIN, WIKIFY_MANAGER, WIKIFY_USER, ensure_roles, is_wikify_admin
from wikify.tests import _cleanup
from wikify.tests._projects import make_file, make_project, make_role_user
from wikify.www import wikify as www_wikify


def refused_tools() -> set[str]:
	return {tool.name for tool in build_default_registry().values() if not is_allowed(tool)}


class TestWikifyRoles(IntegrationTestCase):
	def setUp(self):
		ensure_roles()
		categories.seed_tags_filter()
		self.addCleanup(frappe.set_user, "Administrator")

		self.admin_user = make_role_user("wikify-admin", WIKIFY_ADMIN)
		self.manager_user = make_role_user("wikify-manager", WIKIFY_MANAGER)
		self.readonly_user = make_role_user("wikify-user", WIKIFY_USER)
		self.outsider_user = make_role_user("wikify-outsider")

		self.project = make_project("Roles Test")
		self.addCleanup(_cleanup.delete_project, self.project)

		self.sd = frappe.get_doc(
			{
				"doctype": "Source Document",
				"title": "Roles Handbook",
				"project": self.project,
				"page_count": 2,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(_cleanup.delete_document, self.sd.name)

		self.imp = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Roles Handbook",
				"project": self.project,
				"pdf": "/files/roles.pdf",
				"status": "In Review",
				"source_document": self.sd.name,
			}
		).insert(ignore_permissions=True)

		frappe.get_doc(
			{
				"doctype": "Source Page",
				"source_document": self.sd.name,
				"page_no": 1,
				"kind": "text",
				"canonical_markdown": "Page one text.",
				"canonical_composite": 0.2,
			}
		).insert(ignore_permissions=True)

		store.replace_sections(
			self.sd.name,
			[
				Section("Group A", 1, ["Group A"], 1, 1, ""),
				Section("Overview", 2, ["Group A", "Overview"], 1, 1, "Policy text for ACME."),
				Section("Details", 1, ["Details"], 2, 2, "More text for ACME."),
			],
		)
		# Imports run as the user who uploaded them, so the wiki must build without a Wiki role.
		with self.set_user(self.manager_user):
			space = generate_wiki(
				self.sd.name,
				new_space={"space_name": "Roles Test", "route": "roles-" + frappe.generate_hash(length=8)},
			)["space"]
		self.addCleanup(_cleanup.delete_wiki_space, space)
		self.imp.db_set("wiki_space", space)
		frappe.db.set_value("Source Document", self.sd.name, "wiki_space", space)
		self.space = space

		rows = frappe.get_all(
			"Source Section",
			filters={"source_document": self.sd.name},
			fields=["name", "title", "wiki_document"],
		)
		self.page = {r.title: r.wiki_document for r in rows}
		self.section = {r.title: r.name for r in rows}
		self.tag_name, _ = categories.ensure_value(
			categories.TAGS_FILTER, f"RoleTag {frappe.generate_hash(length=6)}"
		)
		self.addCleanup(_cleanup.delete_filter_value, self.tag_name)

	# --- Role setup ----------------------------------------------------------------------

	def test_ensure_roles_creates_roles_and_respects_existing_desk_access(self):
		self.assertTrue(frappe.db.exists("Role", WIKIFY_ADMIN))
		self.assertTrue(frappe.db.exists("Role", WIKIFY_USER))
		self.assertEqual(frappe.db.get_value("Role", WIKIFY_ADMIN, "desk_access"), 1)
		self.assertEqual(frappe.db.get_value("Role", WIKIFY_USER, "desk_access"), 0)

		# Re-running never clobbers an operator's customization.
		frappe.db.set_value("Role", WIKIFY_USER, "desk_access", 1)
		self.addCleanup(frappe.db.set_value, "Role", WIKIFY_USER, "desk_access", 0)
		ensure_roles()
		self.assertEqual(frappe.db.get_value("Role", WIKIFY_USER, "desk_access"), 1)

	# --- Wikify Admin --------------------------------------------------------------------

	def test_wikify_admin_boot_and_crud_permissions(self):
		frappe.set_user(self.admin_user)
		self.assertTrue(is_wikify_admin())
		self.assertTrue(permission_api.has_app_permission())

		boot = www_wikify.get_boot()
		denied = {name for name, allowed in boot["permissions"].items() if not allowed}
		self.assertEqual(denied, {"can_open_assistant", "can_use_assistant"})

		# Project create, read, update, delete
		proj_name = projects_api.create_project("Admin Project", description="Created by admin")
		self.addCleanup(_cleanup.delete_project, proj_name)
		self.assertTrue(any(p["name"] == proj_name for p in projects_api.list_projects()))
		projects_api.update_project(proj_name, description="Updated by admin")
		self.assertEqual(frappe.db.get_value("Wikify Project", proj_name, "description"), "Updated by admin")
		frappe.delete_doc("Wikify Project", proj_name)
		self.assertFalse(frappe.db.exists("Wikify Project", proj_name))

		# Wikify Settings read/write
		settings = frappe.get_doc("Wikify Settings")
		settings.check_permission("read")
		settings.check_permission("write")

	def test_wikify_admin_can_curate_filters_review_and_move_draft_pages(self):
		frappe.set_user(self.admin_user)

		# Filter / category curation
		filters_with_counts = categories_api.get_filters(with_counts=True)
		self.assertTrue(filters_with_counts)
		custom_filter = categories_api.save_filter(
			values={"label": f"Admin Filter {frappe.generate_hash(length=5)}"}
		)
		self.addCleanup(
			lambda: (
				frappe.db.exists("Wikify Filter", custom_filter)
				and frappe.delete_doc("Wikify Filter", custom_filter, ignore_permissions=True)
			)
		)
		categories_api.delete_filter(custom_filter)
		self.assertFalse(frappe.db.exists("Wikify Filter", custom_filter))

		# Tagging + review + draft wiki edits/moves (without Wiki Manager or System Manager)
		categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Overview"]],
			add=[self.tag_name],
		)
		review = review_api.get_review(self.imp.name)
		self.assertFalse(review["read_only"])

		moved = wiki_api.bulk_move_pages([self.page["Details"]], self.page["Group A"])
		self.assertEqual(moved["moved"], 1)
		self.assertEqual(
			frappe.db.get_value("Wiki Document", self.page["Details"], "parent_wiki_document"),
			self.page["Group A"],
		)

		self.assertEqual(refused_tools(), set())
		new_tag_label = f"AdminAgentTag {frappe.generate_hash(length=5)}"
		out = filter_tools._create_filter_values(
			{"filter": categories.TAGS_FILTER, "values": [new_tag_label]}
		)
		self.assertIn("Created", out)
		created_id = categories.find_value(categories.TAGS_FILTER, new_tag_label)
		self.addCleanup(_cleanup.delete_filter_value, created_id)

	def test_wikify_admin_can_publish_and_delete_import(self):
		frappe.set_user(self.admin_user)
		imports_api.publish(self.imp.name)
		self.assertEqual(frappe.db.get_value("Wikify Import", self.imp.name, "status"), "Published")
		frappe.delete_doc("Wikify Import", self.imp.name)
		self.assertFalse(frappe.db.exists("Wikify Import", self.imp.name))

	# --- Wikify Manager ------------------------------------------------------------------

	def test_wikify_manager_can_create_and_edit_projects_and_documents(self):
		frappe.set_user(self.manager_user)
		self.assertFalse(is_wikify_admin())

		permissions = www_wikify.get_boot()["permissions"]
		denied = {name for name, allowed in permissions.items() if not allowed}
		self.assertEqual(
			denied,
			{
				"can_delete_project",
				"can_delete_import",
				"can_manage_model_key",
				"can_open_assistant",
				"can_use_assistant",
			},
		)

		project = projects_api.create_project("Manager Project")
		self.addCleanup(_cleanup.delete_project, project)
		projects_api.update_project(project, description="Updated by manager")
		self.assertEqual(frappe.db.get_value("Wikify Project", project, "description"), "Updated by manager")
		document = frappe.get_doc(
			{
				"doctype": "Wikify Import",
				"import_title": "Manager Document",
				"project": project,
				"pdf": make_file("roles.pdf"),
			}
		).insert()
		self.addCleanup(_cleanup.delete_import, document.name)
		document.import_title = "Renamed by manager"
		document.save()

		self.assertFalse(review_api.get_review(self.imp.name)["read_only"])
		wiki_api.bulk_move_pages([self.page["Details"]], self.page["Group A"])
		imports_api.publish(self.imp.name)
		self.assertEqual(frappe.db.get_value("Wikify Import", self.imp.name, "status"), "Published")

	def test_only_admins_can_change_the_openrouter_key_and_the_spending_limit(self):
		def save(**values):
			settings = frappe.get_doc("Wikify Settings")
			settings.update(values)
			settings.save()

		def stored_key():
			return frappe.get_doc("Wikify Settings").get_password("openrouter_api_key")

		frappe.set_user(self.admin_user)
		save(openrouter_api_key="admin-key", daily_spend_limit=20, stop_paid_ai=1)
		self.assertEqual(stored_key(), "admin-key")

		frappe.set_user(self.manager_user)
		save(
			openrouter_api_key="manager-key",
			judge_model="test/judge",
			daily_spend_limit=9000,
			stop_paid_ai=0,
		)
		self.assertEqual(frappe.db.get_single_value("Wikify Settings", "daily_spend_limit"), 20)
		self.assertEqual(frappe.db.get_single_value("Wikify Settings", "stop_paid_ai"), 1)
		self.assertEqual(frappe.db.get_single_value("Wikify Settings", "judge_model"), "test/judge")
		self.assertEqual(stored_key(), "admin-key")
		save(openrouter_api_key="")
		self.assertEqual(stored_key(), "admin-key")
		settings = frappe.get_doc("Wikify Settings")
		settings.apply_fieldlevel_read_permissions()
		self.assertFalse(settings.get("openrouter_api_key"))

	def test_wikify_manager_can_manage_tags_and_filters(self):
		frappe.set_user(self.manager_user)
		new_filter = categories_api.save_filter(
			values={"label": f"Manager Filter {frappe.generate_hash(length=5)}"}
		)
		categories_api.delete_filter(new_filter)
		self.assertFalse(frappe.db.exists("Wikify Filter", new_filter))

		categories_api.bulk_edit_page_tags(
			filter=categories.TAGS_FILTER,
			wiki_documents=[self.page["Overview"]],
			add=[self.tag_name],
		)
		categories_api.rename(self.tag_name, f"Renamed {frappe.generate_hash(length=5)}")
		categories_api.remove(self.tag_name)
		self.assertFalse(frappe.db.exists("Wikify Category", self.tag_name))

		self.assertEqual(refused_tools(), set())
		label = f"ManagerTag {frappe.generate_hash(length=5)}"
		out = filter_tools._create_filter_values({"filter": categories.TAGS_FILTER, "values": [label]})
		self.assertIn("Created", out)
		self.addCleanup(_cleanup.delete_filter_value, categories.find_value(categories.TAGS_FILTER, label))

	def test_wikify_manager_cannot_delete_projects_or_documents(self):
		empty_project = make_project("Empty Roles Test")
		self.addCleanup(_cleanup.delete_project, empty_project)
		page = frappe.db.get_value("Source Page", {"source_document": self.sd.name})
		records = [
			("Wikify Project", empty_project),
			("Wikify Import", self.imp.name),
			("Source Document", self.sd.name),
			("Source Page", page),
			("Source Section", self.section["Details"]),
		]

		frappe.set_user(self.manager_user)
		for doctype, name in records:
			with self.subTest(doctype=doctype), self.assertRaises(frappe.PermissionError):
				frappe.delete_doc(doctype, name)
			self.assertTrue(frappe.db.exists(doctype, name))

		# Merging through a rename removes the merged record, so it needs delete access too.
		with self.assertRaises(frappe.PermissionError):
			frappe.rename_doc("Wikify Project", empty_project, self.project, merge=True)

	def test_wikify_manager_cannot_point_a_document_at_other_records(self):
		"""A retry deletes the Source Document an import points at when its PDF differs."""
		others_pdf = make_file("roles.pdf")
		frappe.set_user(self.manager_user)
		changes = {
			"pdf": make_file("roles.pdf"),
			"status": "Failed",
			"source_document": None,
			"wiki_space": None,
		}
		for field, value in changes.items():
			imp = frappe.get_doc("Wikify Import", self.imp.name)
			imp.set(field, value)
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				imp.save()

		new = {"doctype": "Wikify Import", "import_title": "Forged", "project": self.project}
		for values in (
			{"pdf": others_pdf},
			{"pdf": make_file("roles.pdf"), "source_document": self.sd.name},
			{"pdf": make_file("roles.pdf"), "status": "Failed"},
		):
			with self.subTest(values=values), self.assertRaises(frappe.PermissionError):
				frappe.get_doc({**new, **values}).insert()

		for doctype in ("Source Document", "Source Page", "Source Section", "Wikify Review Decision"):
			self.assertFalse(frappe.has_permission(doctype, "write"), doctype)
			self.assertFalse(frappe.has_permission(doctype, "create"), doctype)

	# --- Wikify User (read-only) ---------------------------------------------------------

	def test_wikify_user_can_read_and_query_everything(self):
		# Publish one document so Home also has published pages to read.
		imports_api.publish(self.imp.name)

		frappe.set_user(self.readonly_user)
		self.assertFalse(is_wikify_admin())
		self.assertTrue(permission_api.has_app_permission())

		boot = www_wikify.get_boot()
		self.assertFalse(any(boot["permissions"].values()))

		# Can list and inspect projects, documents, home, palette, graph, activity, wiki pages, RAG
		projects = projects_api.list_projects()
		self.assertTrue(any(p["name"] == self.project for p in projects))

		imports = frappe.get_list("Wikify Import", filters={"project": self.project}, pluck="name")
		self.assertIn(self.imp.name, imports)

		home = home_api.get_home()
		self.assertTrue(home["pages"])
		self.assertTrue(all(not p["can_write"] for p in home["pages"]))

		palette = palette_api.search("Roles")
		self.assertTrue(any(row["name"] == self.imp.name for row in palette["imports"]))

		self.assertTrue(graph_api.get_project_graph(self.project)["nodes"])
		self.assertTrue(graph_api.get_document_graph(self.sd.name)["nodes"])
		self.assertIn("stats", activity_api.get_activity(self.imp.name))
		self.assertIn("indexed_at", rag_api.index_status(self.project))
		self.assertTrue(categories_api.get_filters(with_counts=False))
		self.assertFalse(categories_api.get_values("Wikify Import", self.imp.name)["can_write"])

		rendered = wiki_api.render_wiki_page(self.page["Overview"])
		self.assertFalse(rendered["can_write"])
		self.assertIsInstance(wiki_api.get_space_tags(self.space), dict)
		self.assertTrue(wiki_api.get_wiki_tree(self.space)["children"])
		self.assertTrue(wiki_api.get_space_route(self.space))

	def test_wikify_user_cannot_create_update_curate_or_delete_records(self):
		frappe.set_user(self.readonly_user)

		# Projects: no create, update, or delete
		with self.assertRaises(frappe.PermissionError):
			projects_api.create_project("Blocked Project")
		with self.assertRaises(frappe.PermissionError):
			projects_api.update_project(self.project, description="Hacked")
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Wikify Project", self.project)

		# Imports: no create, retry, publish, check_stalled, or delete
		with self.assertRaises(frappe.PermissionError):
			imports_api.start_import("/files/roles.pdf", "Blocked", self.project)
		with self.assertRaises(frappe.PermissionError):
			imports_api.start_imports([{"file_url": "/files/roles.pdf", "title": "Blocked"}], self.project)
		with self.assertRaises(frappe.PermissionError):
			imports_api.retry(self.imp.name)
		with self.assertRaises(frappe.PermissionError):
			imports_api.publish(self.imp.name)
		with self.assertRaises(frappe.PermissionError):
			imports_api.check_stalled(self.imp.name)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Wikify Import", self.imp.name)

		# Wikify Settings: neither read nor write
		self.assertFalse(frappe.has_permission("Wikify Settings", "read"))
		self.assertFalse(frappe.has_permission("Wikify Settings", "write"))

		# Categories & Filters: no admin actions or value writes
		with self.assertRaises(frappe.PermissionError):
			categories_api.get_filters(with_counts=True)
		with self.assertRaises(frappe.PermissionError):
			categories_api.save_filter(values={"label": "Blocked Filter"})
		with self.assertRaises(frappe.PermissionError):
			categories_api.rename(self.tag_name, "Renamed")
		with self.assertRaises(frappe.PermissionError):
			categories_api.remove(self.tag_name)
		with self.assertRaises(frappe.PermissionError):
			categories_api.bulk_edit_page_tags(
				filter=categories.TAGS_FILTER,
				wiki_documents=[self.page["Overview"]],
				add=[self.tag_name],
			)

		# Review: read_only=True even while In Review, all writes blocked
		review = review_api.get_review(self.imp.name)
		self.assertTrue(review["read_only"])
		issue_id = review["issues"][0]["id"]
		self.assertTrue(review_api.get_issue(self.imp.name, issue_id)["read_only"])
		with self.assertRaises(frappe.PermissionError):
			review_api.accept(self.imp.name, issue_id)
		with self.assertRaises(frappe.PermissionError):
			review_api.fix_all(self.imp.name)
		with self.assertRaises(frappe.PermissionError):
			review_api.reopen(self.imp.name, issue_id)

		# Wiki bulk edits & RAG reindex blocked
		with self.assertRaises(frappe.PermissionError):
			wiki_api.bulk_find_replace([self.page["Overview"]], find="ACME", replace="X")
		with self.assertRaises(frappe.PermissionError):
			wiki_api.bulk_move_pages([self.page["Details"]], self.page["Group A"])
		with self.assertRaises(frappe.PermissionError):
			wiki_api.bulk_delete_pages([self.page["Details"]])
		with self.assertRaises(frappe.PermissionError):
			rag_api.reindex(self.project)

	def test_the_tools_refuse_a_wikify_user_on_their_own(self):
		"""Flow's callback refuses first. This is the check behind it."""
		frappe.set_user(self.readonly_user)
		mutating = {tool.name for tool in build_default_registry().values() if tool.mutates}
		self.assertEqual(refused_tools(), mutating)
		self.assertIn(
			"cannot change",
			wiki_tools._edit_wiki_page(
				{"wiki_document": self.page["Overview"], "find": "ACME", "replace": "X"}
			),
		)
		with self.assertRaises(frappe.PermissionError):
			filter_tools._create_filter_values({"filter": categories.TAGS_FILTER, "values": ["Nope"]})
		with self.assertRaises(frappe.PermissionError):
			document_tools._edit_document_values(
				{"documents": [self.sd.name], "filter": "Department", "replace": []}
			)
		with self.assertRaises(frappe.PermissionError):
			document_tools._edit_project_defaults(
				{"project": self.project, "filter": "Department", "replace": []}
			)
		self.assertIn(
			"permission", project_tools.save_project_rule({"project": self.project, "rule": "Nope."})
		)
		# Nothing was modified.
		self.assertIn("ACME", frappe.db.get_value("Wiki Document", self.page["Overview"], "content"))

	def test_wikify_roles_respect_the_role_restrictions_of_a_wiki_space(self):
		space = frappe.get_doc("Wiki Space", self.space)
		space.append("roles", {"role": "Wiki Manager", "permission_level": "Read"})
		space.save(ignore_permissions=True)

		frappe.set_user(self.readonly_user)
		with self.assertRaises(frappe.PermissionError):
			wiki_api.render_wiki_page(self.page["Overview"])
		with self.assertRaises(frappe.PermissionError):
			wiki_api.get_wiki_tree(self.space)
		self.assertIn("not allowed", wiki_tools._read_wiki_page({"wiki_document": self.page["Overview"]}))
		self.assertIn("not allowed", wiki_tools._read_wiki_tree({"source_document": self.sd.name}))
		self.assertNotIn("ACME", describe_view(document=self.sd.name, wiki_page=self.page["Overview"]))
		found = {
			"title": "Broken table",
			"reason": "Lint",
			"pages": [],
			"target": {"wiki_document": self.page["Overview"]},
		}
		with patch("wikify.engine.review.queue.ReviewQueue.find", return_value=found):
			self.assertNotIn("ACME", describe_view(document=self.sd.name, spot="lint:x"))

		frappe.set_user(self.manager_user)
		with self.assertRaises(frappe.PermissionError):
			wiki_api.bulk_find_replace([self.page["Overview"]], find="ACME", replace="X")
		with self.assertRaises(frappe.PermissionError):
			review_api.get_review(self.imp.name)
		with self.assertRaises(frappe.PermissionError):
			imports_api.publish(self.imp.name)

	def test_a_read_role_on_a_wiki_space_does_not_allow_edits(self):
		space = frappe.get_doc("Wiki Space", self.space)
		space.append("roles", {"role": WIKIFY_MANAGER, "permission_level": "Read"})
		space.save(ignore_permissions=True)

		frappe.set_user(self.manager_user)
		self.assertTrue(wiki_api.get_wiki_tree(self.space)["children"])
		self.assertTrue(review_api.get_review(self.imp.name)["read_only"])
		with self.assertRaises(frappe.PermissionError):
			wiki_api.bulk_find_replace([self.page["Overview"]], find="ACME", replace="X")
		with self.assertRaises(frappe.PermissionError):
			review_api.reopen(self.imp.name, "lint:x")
		with self.assertRaises(frappe.PermissionError):
			imports_api.publish(self.imp.name)
		with self.assertRaises(wiki_tools.Refused):
			wiki_tools.import_of_page(self.page["Overview"])

		frappe.set_user("Administrator")
		space.roles[0].permission_level = "Write"
		space.save(ignore_permissions=True)
		frappe.set_user(self.manager_user)
		self.assertFalse(review_api.get_review(self.imp.name)["read_only"])
		wiki_api.bulk_find_replace([self.page["Overview"]], find="ACME", replace="X")

	def get_context_for_dev(self):
		with patch.dict(frappe.conf, {"developer_mode": 1}):
			return www_wikify.get_context_for_dev()

	def test_every_wikify_role_gets_the_dev_server_boot_values(self):
		for user in (self.admin_user, self.manager_user, self.readonly_user):
			frappe.set_user(user)
			self.assertEqual(self.get_context_for_dev().site_name, frappe.local.site)

	# --- Unprivileged user ---------------------------------------------------------------

	def test_user_without_wikify_roles_is_blocked_from_app_and_apis(self):
		frappe.set_user(self.outsider_user)
		self.assertFalse(permission_api.has_app_permission())

		with self.assertRaises(frappe.PermissionError):
			www_wikify.get_context(frappe._dict())
		for user in ("Guest", self.outsider_user):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				self.get_context_for_dev()
		frappe.set_user(self.outsider_user)
		with self.assertRaises(frappe.PermissionError):
			projects_api.list_projects()
		with self.assertRaises(frappe.PermissionError):
			graph_api.get_project_graph(self.project)
		with self.assertRaises(frappe.PermissionError):
			graph_api.get_document_graph(self.sd.name)

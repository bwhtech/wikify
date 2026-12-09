from __future__ import annotations

import frappe

from wikify.api.projects import create_project


def get_or_create_project(project_name: str = "Test Project") -> str:
	return frappe.db.get_value("Wikify Project", {"project_name": project_name}) or create_project(
		project_name
	)


def make_project(label: str = "Test Project") -> str:
	return (
		frappe.get_doc(
			{"doctype": "Wikify Project", "project_name": f"{label} {frappe.generate_hash(length=6)}"}
		)
		.insert()
		.name
	)


def make_user(email: str) -> str:
	if name := frappe.db.get_value("User", {"email": email}):
		return name
	user = frappe.get_doc(
		{"doctype": "User", "email": email, "first_name": "Wikify Tester", "send_welcome_email": 0}
	).insert(ignore_permissions=True)
	user.add_roles("Wiki Approver")
	return user.name

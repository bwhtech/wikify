from __future__ import annotations

import frappe
import pymupdf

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


def make_role_user(prefix: str, *roles: str) -> str:
	# The same users serve every test, because Frappe throttles user creation to 60 an hour.
	user = frappe.get_doc("User", make_user(f"{prefix}-tests@example.com"))
	# make_user grants a Wiki role, which would hide what the Wikify roles give on their own.
	user.set("roles", [])
	user.save(ignore_permissions=True)
	if roles:
		user.add_roles(*roles)
	return user.name


def make_pdf(text: str, pages: int = 1) -> bytes:
	document = pymupdf.open()
	for _ in range(pages):
		document.new_page().insert_text((72, 90), text, fontsize=12)
	return document.tobytes()


def make_file(file_name: str, pages: int = 1) -> str:
	uploaded = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{frappe.generate_hash(length=6)}-{file_name}",
			"content": make_pdf(file_name, pages),
			"is_private": 1,
		}
	).insert(ignore_permissions=True)
	return uploaded.file_url

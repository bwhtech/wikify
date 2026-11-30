from __future__ import annotations

import frappe

from wikify.api.projects import create_project


def get_or_create_project(project_name: str = "Test Project") -> str:
	return frappe.db.get_value("Wikify Project", {"project_name": project_name}) or create_project(
		project_name
	)

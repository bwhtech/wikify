from __future__ import annotations

import frappe
from frappe import _

from wikify import categories


@frappe.whitelist(methods=["POST"])
def create_project(
	project_name: str, description: str = "", defaults: dict[str, list[str]] | None = None
) -> str:
	project_name = (project_name or "").strip()
	if not project_name:
		frappe.throw(_("Project name is required."))
	proj = frappe.new_doc("Wikify Project")
	proj.project_name = project_name
	proj.description = description
	proj.insert()
	set_defaults(proj.name, defaults)
	return proj.name


@frappe.whitelist(methods=["POST"])
def update_project(
	name: str,
	project_name: str | None = None,
	description: str | None = None,
	context_prompt: str | None = None,
	agent_model: str | None = None,
	status: str | None = None,
	defaults: dict[str, list[str]] | None = None,
) -> str:
	proj = frappe.get_doc("Wikify Project", name)
	if project_name is not None:
		stripped = project_name.strip()
		if not stripped:
			frappe.throw(_("Project name is required."))
		proj.project_name = stripped
	if description is not None:
		proj.description = description
	if context_prompt is not None:
		proj.context_prompt = context_prompt
	if agent_model is not None:
		proj.agent_model = agent_model
	if status is not None:
		proj.status = status
	proj.save()
	set_defaults(proj.name, defaults)
	return proj.name


def set_defaults(project: str, defaults: dict[str, list[str]] | None) -> None:
	for filter_name, values in (defaults or {}).items():
		categories.set_values(project, filter_name, values, categories.PROJECT)


@frappe.whitelist(methods=["GET", "POST"])
def list_projects() -> list[dict]:
	return frappe.get_list(
		"Wikify Project",
		fields=[
			"name",
			"project_name",
			"description",
			"status",
			"import_count",
		],
		order_by="project_name asc",
		limit_page_length=0,
	)

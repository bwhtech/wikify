from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import frappe

from wikify.agent.context import Ctx
from wikify.roles import is_wikify_admin

ADMIN_ONLY_TOOLS = frozenset({"create_tag", "rename_tag", "merge_tags", "delete_tag"})


@dataclass
class Tool:
	name: str
	side: Literal["server", "terminal"]
	description: str
	parameters: dict
	handler: Callable[[Ctx, dict], str]
	confirm: bool = False
	confirm_summary: Callable[[dict], str] | None = None
	mutates: bool = False


def build_default_registry() -> dict[str, Tool]:
	from wikify.agent.tools import converse, project, read, retrieve, tags, wiki

	registry: dict[str, Tool] = {}
	for module in (read, retrieve, wiki, tags, project, converse):
		for tool in module.TOOLS:
			registry[tool.name] = tool
	return registry


def build_registry_for_user(
	user: str | None = None,
	*,
	project: str | None = None,
	source_document: str | None = None,
) -> dict[str, Tool]:
	"""Return only the tools the user is allowed to execute.

	Admins get every tool. Read-only users (such as Wikify User) receive only non-mutating
	read/query tools so the assistant cannot attempt edits or deletions.
	"""
	registry = build_default_registry()
	if is_wikify_admin(user):
		return registry

	can_write_doc = _can_write_document(user, source_document)
	can_write_proj = _can_write_project(user, project)
	if not (can_write_doc or can_write_proj):
		return {name: tool for name, tool in registry.items() if not tool.mutates}

	return {
		name: tool
		for name, tool in registry.items()
		if name not in ADMIN_ONLY_TOOLS
		and (
			not tool.mutates
			or (name == "save_project_rule" and can_write_proj)
			or (name != "save_project_rule" and can_write_doc)
		)
	}


def _can_write_document(user: str | None, source_document: str | None) -> bool:
	if frappe.has_permission("Wikify Import", "write", user=user):
		return True
	if not source_document:
		return False
	import_name = frappe.db.get_value("Wikify Import", {"source_document": source_document}, "name")
	if not import_name:
		return False
	return bool(frappe.has_permission("Wikify Import", "write", doc=import_name, user=user))


def _can_write_project(user: str | None, project: str | None) -> bool:
	if frappe.has_permission("Wikify Project", "write", user=user):
		return True
	if not project:
		return False
	return bool(frappe.has_permission("Wikify Project", "write", doc=project, user=user))

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import frappe

from wikify.agent.context import Ctx
from wikify.roles import can_manage_wikify

MANAGER_ONLY_TOOLS = frozenset({"create_tag", "rename_tag", "merge_tags", "delete_tag"})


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


def build_registry_for_user(user: str | None = None) -> dict[str, Tool]:
	"""Return only the tools the user is allowed to execute.

	Admins and managers get every tool. Read-only users (such as Wikify User) receive only
	non-mutating read/query tools so the assistant cannot attempt edits or deletions.
	"""
	registry = build_default_registry()
	if can_manage_wikify(user):
		return registry

	can_write_document = frappe.has_permission("Wikify Import", "write", user=user)
	can_write_project = frappe.has_permission("Wikify Project", "write", user=user)
	return {
		name: tool
		for name, tool in registry.items()
		if not tool.mutates
		or (
			name not in MANAGER_ONLY_TOOLS
			and (can_write_project if name == "save_project_rule" else can_write_document)
		)
	}

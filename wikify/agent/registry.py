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
	confirm: bool | Callable[[dict], bool] = False
	confirm_summary: Callable[[dict], str] | None = None
	mutates: bool = False
	# Flow stops waiting for a tool after two minutes unless it runs in the background.
	background: bool | Callable[[dict], bool] = False


def build_default_registry() -> dict[str, Tool]:
	from wikify.agent.tools import converse, project, read, retrieve, review, tags, wiki

	registry: dict[str, Tool] = {}
	for module in (read, retrieve, wiki, review, tags, project, converse):
		for tool in module.TOOLS:
			registry[tool.name] = tool
	return registry


def build_registry_for_user(user: str | None = None) -> dict[str, Tool]:
	"""Return only the tools the user is allowed to execute.

	Admins and managers get every tool. Read-only users (such as Wikify User) receive only
	non-mutating read/query tools so the assistant cannot attempt edits or deletions.
	"""
	return {name: tool for name, tool in build_default_registry().items() if is_allowed(tool, user)}


def is_allowed(tool: Tool, user: str | None = None) -> bool:
	if not tool.mutates or can_manage_wikify(user):
		return True
	if tool.name in MANAGER_ONLY_TOOLS:
		return False
	doctype = "Wikify Project" if tool.name == "save_project_rule" else "Wikify Import"
	return bool(frappe.has_permission(doctype, "write", user=user))

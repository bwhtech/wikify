from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import frappe

from wikify.roles import can_manage_wikify

MANAGER_ONLY_TOOLS = frozenset(
	{
		"create_filter",
		"edit_filter",
		"delete_filter",
		"create_filter_values",
		"rename_filter_value",
		"merge_filter_values",
		"delete_filter_value",
	}
)
PROJECT_TOOLS = frozenset({"save_project_rule", "edit_project_defaults"})


@dataclass
class Tool:
	name: str
	description: str
	parameters: dict
	handler: Callable[[dict], str]
	mutates: bool = False
	# What the approval card says. It changes nothing, and raises when the call cannot run.
	card: Callable[[dict], str] | None = None
	# Flow stops waiting for a tool after two minutes unless it runs in the background.
	background: bool | Callable[[dict], bool] = False

	def __post_init__(self) -> None:
		if self.mutates != bool(self.card):
			raise TypeError(f"{self.name} must have a card if it changes something, and only then.")


def build_default_registry() -> dict[str, Tool]:
	from wikify.agent.tools import documents, filters, project, read, retrieve, review, tags, wiki

	registry: dict[str, Tool] = {}
	for module in (read, retrieve, wiki, review, filters, documents, tags, project):
		for tool in module.TOOLS:
			registry[tool.name] = tool
	return registry


def is_allowed(tool: Tool) -> bool:
	"""Whether the session user's role may run the tool. Anyone may run one that only reads."""
	if not tool.mutates or can_manage_wikify():
		return True
	if tool.name in MANAGER_ONLY_TOOLS:
		return False
	doctype = "Wikify Project" if tool.name in PROJECT_TOOLS else "Wikify Import"
	return bool(frappe.has_permission(doctype, "write"))

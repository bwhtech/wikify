from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from wikify.agent.context import Ctx


@dataclass
class Tool:
	name: str
	description: str
	parameters: dict
	handler: Callable[[Ctx, dict], str]
	confirm: bool = False
	confirm_summary: Callable[[dict], str] | None = None
	mutates: bool = False


def build_default_registry() -> dict[str, Tool]:
	from wikify.agent.tools import pipeline, project, read, retrieve, taxonomy, wiki

	registry: dict[str, Tool] = {}
	for module in (read, retrieve, wiki, taxonomy, pipeline, project):
		for tool in module.TOOLS:
			registry[tool.name] = tool
	return registry

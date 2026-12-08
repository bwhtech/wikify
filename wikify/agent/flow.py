"""Wikify's agent on Frappe Flow: the Wikify tools as Flow tools, declared under `flow_agents`."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.flow import Agent, Tool, ToolContext
from frappe.flow.tools.builtins import read_screen

from wikify.agent import registry
from wikify.agent.context import Ctx
from wikify.agent.prompts import INSTRUCTIONS
from wikify.api.permission import has_app_permission

AGENT_NAME = "Wikify"
DESCRIPTION = "Reviews and fixes the draft wikis Wikify builds from PDFs."
BACKGROUND_TOOLS = {"rewrite_wiki_page_from_pdf"}
# What a change touches, so open views reload only what it changed.
TOOL_LAYERS = {
	"edit_wiki_page": ["wiki"],
	"add_page_image": ["wiki"],
	"rewrite_wiki_page_from_pdf": ["wiki", "page"],
	"rename_wiki_page": ["wiki"],
	"move_wiki_page": ["wiki"],
	"create_wiki_page": ["wiki"],
	"delete_wiki_page": ["wiki"],
	"set_section_type": ["tree"],
	"reclassify": ["tree"],
	"create_section_type": ["taxonomy"],
	"rename_section_type": ["taxonomy"],
	"merge_section_types": ["taxonomy", "tree"],
}


def as_flow_tool(tool: registry.Tool) -> Tool:
	def run(*, ctx: ToolContext, **args) -> str:
		if not has_app_permission():
			return _("You don't have access to Wikify.")
		# before the handler runs: a deleted page no longer names its document
		documents = touched_documents(args) if tool.mutates else []
		result = tool.handler(Ctx(), args)
		if tool.mutates:
			frappe.publish_realtime(
				"wikify_agent_mutation",
				{"source_documents": documents, "layers": TOOL_LAYERS.get(tool.name, ["document"])},
				user=ctx.user,
				after_commit=True,
			)
		return result

	return Tool(
		name=tool.name,
		description=tool.description,
		parameters=tool.parameters,
		func=run,
		requires_confirmation=tool.confirm,
		confirm_prompt=tool.confirm_summary,
		background=tool.name in BACKGROUND_TOOLS,
	)


def touched_documents(tool_args: dict) -> list[str]:
	from wikify.agent.tools.wiki import document_of_page

	documents = {Ctx().default_document(tool_args.get("source_document"))}
	documents |= {
		document_of_page(tool_args[key]) for key in ("wiki_document", "parent") if tool_args.get(key)
	}
	return sorted(document for document in documents if document)


TOOLS = [as_flow_tool(tool) for tool in registry.build_default_registry().values()]
# Flow calls a tool back by its import path, so each must be a module attribute.
globals().update({tool.name: tool for tool in TOOLS})


def agents() -> list[Agent]:
	"""The `flow_agents` hook. A Flow Agent needs a model, so there is none until Flow has one."""
	model = frappe.db.get_value("Flow Model", {"enabled": 1, "embedding": 0}, "name", order_by="creation asc")
	if not model:
		return []
	return [
		Agent(
			name=AGENT_NAME,
			model=model,
			description=DESCRIPTION,
			instructions=INSTRUCTIONS,
			tools=[read_screen, *TOOLS],
		)
	]


def sync_on_new_model(doc, method=None) -> None:
	"""Flow syncs code agents on migrate only, so the first chat model would leave Wikify's unmade."""
	if doc.enabled and not doc.embedding:
		for agent in agents():
			agent.sync()

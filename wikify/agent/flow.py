"""Wikify's agent on Frappe Flow: the assistant tools as Flow tools, declared under `flow_agents`."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.flow import Agent, Tool, ToolContext

from wikify.agent import registry
from wikify.agent.context import Ctx
from wikify.agent.prompts import INSTRUCTIONS
from wikify.api.permission import has_app_permission

AGENT = "Wikify"
AGENT_NAME = f"wikify/{AGENT}"
DESCRIPTION = "Answers questions about the wikis Wikify builds from PDFs, and fixes them during review."
# Flow keeps its own chat history and asks questions itself.
WITHOUT_FLOW_TOOL = {"read_history", "ask_clarification"}
# Flow stops waiting for a tool after two minutes unless it runs in the background.
BACKGROUND_TOOLS = {"rewrite_wiki_page_from_pdf"}


def agents() -> list[Agent]:
	"""The `flow_agents` hook. A Flow Agent needs a model, so there is none until the site has one."""
	model = frappe.db.get_value("Flow Model", {"enabled": 1, "embedding": 0}, "name", order_by="creation asc")
	if not model:
		return []
	return [Agent(name=AGENT, model=model, description=DESCRIPTION, instructions=INSTRUCTIONS, tools=TOOLS)]


def sync_on_first_model(doc, method=None) -> None:
	"""Flow syncs agents only on migrate, which may be long after the site gets its first model."""
	if not frappe.db.exists("Flow Agent", AGENT_NAME):
		for agent in agents():
			agent.sync()


def as_flow_tool(tool: registry.Tool) -> Tool:
	def run(*, ctx: ToolContext, **args) -> str:
		if not has_app_permission():
			frappe.throw(_("You do not have access to Wikify."), frappe.PermissionError)
		if not registry.is_allowed(tool):
			frappe.throw(_("Your role cannot make this change in Wikify."), frappe.PermissionError)
		return tool.handler(Ctx(session=ctx.session_id, user=ctx.user), args)

	return Tool(
		name=tool.name,
		description=tool.description,
		parameters=tool.parameters,
		func=run,
		# A call the role cannot make is refused at once, with no card to approve first.
		requires_confirmation=(lambda args: registry.is_allowed(tool)) if tool.confirm else False,
		confirm_prompt=tool.confirm_summary,
		# Without it, Flow's Auto mode lets a helper model approve the call for the user.
		needs_user=tool.confirm,
		background=tool.name in BACKGROUND_TOOLS,
	)


TOOLS = [
	as_flow_tool(tool)
	for tool in registry.build_default_registry().values()
	if tool.name not in WITHOUT_FLOW_TOOL
]
# Flow calls a tool back by its import path, so each one must be a module attribute.
globals().update({tool.name: tool for tool in TOOLS})

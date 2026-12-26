"""Wikify's agent on Frappe Flow: the assistant tools as Flow tools, declared under `flow_agents`."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from functools import partial

import frappe
from frappe import _
from frappe.flow import Agent, Tool, ToolContext, tool
from frappe.flow.api.setup import can_connect
from frappe.flow.lib.model import is_enabled
from frappe.flow.lib.tool import Pending

from wikify.agent import registry
from wikify.agent.prompts import INSTRUCTIONS
from wikify.api.permission import assert_app_permission
from wikify.errors import ReadableError, known_message, note_failure

AGENT = "Wikify"
AGENT_NAME = f"wikify/{AGENT}"
DESCRIPTION = "Answers questions about the wikis Wikify builds from PDFs, and fixes them during review."
CHANGE_EVENT = "wikify_agent_mutation"
VIEW_EVENT = "wikify_current_view"
VIEW_TIMEOUT = 20
CARD_LIFETIME = 24 * 60 * 60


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


def can_use_assistant() -> bool:
	"""Whether the site has the agent, which needs a chat model, and this user may chat with it."""
	return bool(
		is_enabled()
		and frappe.db.get_value("Flow Agent", AGENT_NAME, "enabled")
		and frappe.has_permission("Flow Agent", "read", AGENT_NAME)
		and frappe.has_permission("Flow Session", "create")
	)


def can_open_assistant() -> bool:
	"""Also true for a user who can connect a model, because Flow's panel sets that up."""
	return can_use_assistant() or can_connect()


def readable_chats(chats: set[str]) -> set[str]:
	"""The chats this user may open. A chat is private to its owner until they share it."""
	if not chats or not can_use_assistant():
		return set()
	existing = frappe.get_all("Flow Session", filters={"name": ("in", chats)}, pluck="name")
	return {chat for chat in existing if frappe.has_permission("Flow Session", "read", chat)}


CARD_NOTE = (
	"The call itself shows the user a card with the change, to approve or deny. "
	"Call it as soon as they ask for the change, and never ask for a go-ahead in the chat first."
)


@contextmanager
def readable_errors():
	"""Flow puts the text of an exception in the chat, so an unexpected one gets a plain text."""
	try:
		yield
	except frappe.PermissionError:
		raise
	except Exception as error:
		if isinstance(error, frappe.ValidationError) and known_message(error):
			raise
		raise ReadableError(note_failure(error)) from error


def as_flow_tool(tool: registry.Tool) -> Tool:
	def run(*, ctx: ToolContext, **args) -> str:
		assert_app_permission()
		if not registry.is_allowed(tool):
			frappe.throw(_("Your role cannot make this change in Wikify."), frappe.PermissionError)
		frappe.flags.wikify_chat = ctx.session_id
		try:
			with readable_errors():
				if tool.mutates:
					assert_approved(tool, args, ctx.session_id)
				result = tool.handler(args)
		finally:
			frappe.flags.wikify_chat = None
		if tool.mutates:
			frappe.publish_realtime(CHANGE_EVENT, {"tool": tool.name}, user=ctx.user, after_commit=True)
		return result

	def asks(call: dict) -> bool:
		"""A call that cannot run is refused at once, with no card to approve first."""
		if not registry.is_allowed(tool):
			return False
		try:
			assert_app_permission()
			tool.card(call)
		except frappe.ValidationError, frappe.PermissionError:
			return False
		return True

	def in_background(call: dict) -> bool:
		"""A call that cannot run must not wait for a worker to say so."""
		wanted = tool.background(call) if callable(tool.background) else tool.background
		with readable_errors():
			return bool(wanted) and asks(call)

	return Tool(
		name=tool.name,
		description=f"{tool.description} {CARD_NOTE}" if tool.mutates else tool.description,
		parameters=tool.parameters,
		func=run,
		requires_confirmation=asks if tool.mutates else False,
		confirm_prompt=partial(show_card, tool) if tool.mutates else None,
		# Without it, Flow's Auto mode lets a helper model approve the call for the user.
		needs_user=tool.mutates,
		background=in_background if tool.background else False,
	)


def show_card(tool: registry.Tool, call: dict) -> str:
	try:
		card = tool.card(call)
	except Exception:
		# Flow would replace a card that fails with one that its Auto mode can approve.
		return json.dumps(call, indent=2, default=str)
	frappe.cache.set_value(shown_card_key(tool, call), card, expires_in_sec=CARD_LIFETIME)
	return card


def assert_approved(tool: registry.Tool, args: dict, session: str) -> None:
	"""Refuse a change unless its card is the one the user saw. Flow runs a call with no card of
	Wikify's when it could not get one, or when its list of tools that ask is an old one."""
	card = tool.card(args)
	if frappe.db.get_value("Flow Session", session, "approval_mode") == "Auto-approve":
		return
	key = shown_card_key(tool, args)
	shown = frappe.cache.get_value(key)
	frappe.cache.delete_value(key)
	if shown != card:
		frappe.throw(
			_(
				"Nothing changed. The user did not see a card for this change, or the wiki changed after "
				"they saw it. Make the call again to show a new card. If no card shows, ask the user to "
				"start a new chat."
			)
		)


def shown_card_key(tool: registry.Tool, args: dict) -> str:
	call = json.dumps([frappe.session.user, tool.name, args], sort_keys=True, default=str)
	return f"wikify_shown_card:{hashlib.sha256(call.encode()).hexdigest()}"


@tool
def current_view(*, ctx: ToolContext) -> Pending:
	"""What the user has open in Wikify right now, with ids: the project and its rules, the document,
	the PDF page they scrolled to, the wiki page and the review spot they selected, with their text.
	Call it when the user means what is in front of them ("this page", "here", "this spot") or when
	you need an id they did not give. They can move between messages, so call it again then."""
	assert_app_permission()
	if not ctx.result_token:
		frappe.throw(_("current_view can only answer a call that waits for a result."))
	frappe.publish_realtime(VIEW_EVENT, {"session": ctx.session_id, "token": ctx.result_token}, user=ctx.user)
	return Pending(timeout=VIEW_TIMEOUT)


TOOLS = [current_view, *(as_flow_tool(tool) for tool in registry.build_default_registry().values())]
# Flow calls a tool back by its import path, so each one must be a module attribute.
globals().update({tool.name: tool for tool in TOOLS})

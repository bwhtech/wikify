"""Ask the assistant: the model edits one wiki page in memory with find and replace. The
result is a proposal the user applies like any other fix; nothing is written here."""

from __future__ import annotations

import json

import frappe

from wikify.agent import llm
from wikify.agent.registry import Tool
from wikify.agent.tools.wiki import apply_edit
from wikify.engine.review.rules import fingerprint

MAX_ROUNDS = 6
PROPOSAL_TTL = 24 * 60 * 60

EDIT_TOOL = Tool(
	name="edit_wiki_page",
	description=(
		"Replace one exact, unique piece of the wiki page. `find` must occur exactly once; "
		"include enough surrounding text to make it unique. `replace` may be empty to delete."
	),
	parameters={
		"type": "object",
		"properties": {"find": {"type": "string"}, "replace": {"type": "string"}},
		"required": ["find", "replace"],
	},
	handler=lambda ctx, args: "",
	mutates=True,
)

SYSTEM = (
	"You fix one page of a wiki that was built from a PDF. The user tells you what to change. "
	"Make the change with edit_wiki_page, one call per change, and change nothing else. "
	"Keep the markdown valid. When you are done, reply with one short sentence and no tool call."
)


def accumulate_tool_call(calls: dict[int, dict], delta) -> None:
	"""Merge one streamed tool call delta into `calls`, keyed by the call's index."""
	entry = calls.setdefault(delta.index or 0, {"id": "", "name": "", "arguments": ""})
	if getattr(delta, "id", None):
		entry["id"] = delta.id
	function = getattr(delta, "function", None)
	if function:
		if getattr(function, "name", None):
			entry["name"] = function.name
		if getattr(function, "arguments", None):
			entry["arguments"] += function.arguments


def proposal_key(source_document: str, issue_id: str) -> str:
	return f"wikify_review_ask:{source_document}:{issue_id}"


def get_proposal(source_document: str, issue_id: str, content: str) -> dict | None:
	"""The stored proposal, if the page still holds the content it was made from."""
	proposal = frappe.cache().get_value(proposal_key(source_document, issue_id))
	return proposal if proposal and proposal["base"] == fingerprint(content) else None


def save_proposal(source_document: str, issue_id: str, base: str, content: str, instruction: str) -> None:
	frappe.cache().set_value(
		proposal_key(source_document, issue_id),
		{"base": fingerprint(base), "content": content, "instruction": instruction},
		expires_in_sec=PROPOSAL_TTL,
	)


def clear_proposal(source_document: str, issue_id: str) -> None:
	frappe.cache().delete_value(proposal_key(source_document, issue_id))


def propose(content: str, issue: dict, instruction: str, model: str, project_context: str = "") -> str:
	"""The page after the model's edits. Raises when the model changes nothing."""
	context = f"\n\nAbout this project: {project_context}" if project_context else ""
	messages = [
		{"role": "system", "content": SYSTEM + context},
		{
			"role": "user",
			"content": (
				f"Review note: {issue['title']}. {issue['reason']}\n\n"
				f"What to change: {instruction}\n\n"
				f"The wiki page:\n\n{content}"
			),
		},
	]
	draft = content
	for _round in range(MAX_ROUNDS):
		text, calls = complete(model, messages)
		if not calls:
			break
		messages.append(
			{
				"role": "assistant",
				"content": text or None,
				"tool_calls": [
					{
						"id": c["id"],
						"type": "function",
						"function": {"name": c["name"], "arguments": c["arguments"]},
					}
					for c in calls
				],
			}
		)
		for call in calls:
			draft, result = edit(draft, call)
			messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
	if draft == content:
		raise ValueError("The assistant did not change the page. Try saying exactly what to change.")
	return draft


def complete(model: str, messages: list) -> tuple[str, list[dict]]:
	text, calls = "", {}
	for chunk in llm.complete_with_tools(model, messages, [EDIT_TOOL], stream=True):
		delta = chunk.choices[0].delta if chunk.choices else None
		if not delta:
			continue
		text += getattr(delta, "content", None) or ""
		for tool_call in getattr(delta, "tool_calls", None) or []:
			accumulate_tool_call(calls, tool_call)
	return text, [calls[i] for i in sorted(calls)]


def edit(draft: str, call: dict) -> tuple[str, str]:
	if call["name"] != EDIT_TOOL.name:
		return draft, f"Unknown tool {call['name']}. Use edit_wiki_page."
	try:
		args = json.loads(call["arguments"] or "{}")
	except ValueError:
		return draft, "The arguments were not valid JSON."
	new, error = apply_edit(draft, {**args, "mode": "find_replace"})
	return (draft, error) if error else (new, "Done.")

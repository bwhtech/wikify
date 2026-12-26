from __future__ import annotations

import frappe
from frappe import _

from wikify.agent import cards
from wikify.agent.registry import Tool
from wikify.agent.tools.lookup import find_project


def save_project_rule(tool_args: dict) -> str:
	try:
		project, rule = _checked_rule(tool_args)
	except frappe.ValidationError as error:
		return str(error)
	doc = frappe.get_doc("Wikify Project", project.name)
	existing = doc.context_prompt or ""
	separator = "\n" if existing and not existing.endswith("\n") else ""
	doc.context_prompt = f"{existing}{separator}- {rule}"
	doc.save()
	return _(
		'Saved to the context prompt of project {0}. Future AI steps and chats in this project follow it: "{1}"'
	).format(project.project_name, rule)


def _rule_card(tool_args: dict) -> str:
	project, rule = _checked_rule(tool_args)
	return "\n\n".join(
		[
			_("Add this rule to the project {0}:").format(cards.quote(project.project_name)),
			f"+ {rule}",
			_(
				"Every later AI step and chat in the project follows it. You can change it in Project settings."
			),
		]
	)


def _checked_rule(tool_args: dict) -> tuple[frappe._dict, str]:
	rule = " ".join((tool_args.get("rule") or "").split())
	if not rule:
		frappe.throw(_("Provide the `rule` to save."))
	project = find_project(tool_args.get("project"))
	if not project:
		frappe.throw(
			_("Project '{0}' not found. Pass the project id that current_view shows.").format(
				tool_args.get("project")
			)
		)
	if not frappe.has_permission("Wikify Project", "write", project.name):
		frappe.throw(
			_("You don't have permission to edit project '{0}', so the rule was not saved.").format(
				project.project_name
			)
		)
	return project, rule


DESCRIPTION = (
	"Save a standing rule to a project's context prompt, which every future AI step and "
	"chat in that project reads. Appends one line; never changes existing text. Use ONLY "
	"when the user asks for something to apply to future documents in the project, not "
	"for a one-off change. After saving, quote the rule back to the user word for word."
)

TOOLS = [
	Tool(
		name="save_project_rule",
		description=DESCRIPTION,
		parameters={
			"type": "object",
			"properties": {
				"project": {
					"type": "string",
					"description": "The project's id.",
				},
				"rule": {
					"type": "string",
					"description": "The rule as one self-contained sentence, in the user's words.",
				},
			},
			"required": ["project", "rule"],
		},
		handler=save_project_rule,
		card=_rule_card,
		mutates=True,
	),
]

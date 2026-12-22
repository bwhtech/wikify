from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.flow.api import boot, screen_result
from frappe.flow.lib.session import new_session

from wikify.agent.context import describe_view
from wikify.agent.flow import AGENT_NAME
from wikify.api.permission import assert_app_permission
from wikify.api.review import MAX_INSTRUCTION, get_import_for_review
from wikify.engine.review import ReviewQueue


@frappe.whitelist(methods=["POST"])
def answer_current_view(
	session: str,
	token: str,
	project: str | None = None,
	document: str | None = None,
	pdf_page: int | None = None,
	wiki_page: str | None = None,
	spot: str | None = None,
) -> dict[str, bool]:
	"""Answer the agent's current_view call waiting on `token` with what the browser has open."""
	assert_app_permission()
	return screen_result(session, token, screen=describe_view(project, document, pdf_page, wiki_page, spot))


@frappe.whitelist(methods=["POST"])
def ask_about_spot(import_name: str, issue_id: str, message: str) -> dict[str, str]:
	"""Start a chat with Wikify's agent about one review spot, for Flow's panel to open."""
	imp = get_import_for_review(import_name, "write")
	message = message.strip()[:MAX_INSTRUCTION]
	if not message:
		frappe.throw(_("Tell the assistant what to do."))
	found = ReviewQueue(imp.source_document).find(issue_id)
	if not found:
		frappe.throw(_("This item changed. Reload to see the latest."))
	session = new_session(AGENT_NAME, title=found["title"])
	# The ids let the agent work on this spot even after the user opens another page.
	where = f"Spot: {found['id']}\nDocument: {imp.import_title} ({imp.source_document})"
	session.chat(f"{message}\n\n{where}")
	return {"session": session.name}


@frappe.whitelist()
def flow_boot() -> dict[str, Any]:
	"""Replaces Flow's boot. On Wikify's pages it lists only Wikify's agent, because Flow's panel
	starts on the agent the user last picked anywhere, which beats the default."""
	data = boot()
	wikify = [agent for agent in data["agents"] if agent["name"] == AGENT_NAME]
	if wikify and _asked_from_wikify():
		data.update(agents=wikify, default_agent=AGENT_NAME)
	return data


def _asked_from_wikify() -> bool:
	path = urlparse(frappe.get_request_header("Referer") or "").path
	return path == "/wikify" or path.startswith("/wikify/")

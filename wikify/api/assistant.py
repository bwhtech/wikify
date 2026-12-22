from __future__ import annotations

import frappe
from frappe.flow.api import screen_result

from wikify.agent.context import describe_view
from wikify.api.permission import assert_app_permission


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

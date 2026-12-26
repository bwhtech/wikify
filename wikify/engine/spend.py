"""The daily limit on paid AI work, and the switch that stops it. Checked between units of work
(a page, a batch of tags), so a unit that has started is finished and its result is kept."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, today

from wikify.engine import claude_cli, settings


class SpendingStoppedError(frappe.ValidationError):
	pass


def assert_allowed() -> None:
	if reason := stop_reason():
		frappe.throw(reason, SpendingStoppedError)


def stop_reason() -> str | None:
	"""Why no paid work may start now, or None. A site without a key spends nothing."""
	if claude_cli.is_enabled() or not settings.openrouter_key():
		return None
	if stored("stop_paid_ai"):
		return _("AI work is stopped in Wikify Settings. A Wikify Admin can turn it on again.")
	limit = flt(stored("daily_spend_limit")) or settings.DEFAULTS["daily_spend_limit"]
	if spent_today() >= limit:
		return _(
			"Wikify reached its AI spending limit of ${0} for today. Try again tomorrow, or ask a "
			"Wikify Admin to raise the limit."
		).format(f"{limit:g}")
	return None


def stored(field: str):
	# A running job must see a change at once, so this skips the cached settings.
	return frappe.db.get_single_value("Wikify Settings", field, cache=False)


def spent_today() -> float:
	document = frappe.qb.DocType("Source Document")
	total = frappe.qb.from_(document).select(Sum(document.llm_cost_today))
	return flt(total.where(document.llm_cost_date == today()).run()[0][0])

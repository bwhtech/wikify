"""The daily limit on paid AI work, and the switch that stops it. Checked between units of work
(a page, a batch of tags), so a unit that has started is finished and its result is kept.

The cost of today is in Redis, because a job that rolls back has still paid, and jobs that run at
the same time all add to it."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt, today

from wikify.engine import claude_cli, settings
from wikify.errors import AiStoppedError

CACHE_KEY = "wikify_ai_spend"
KEPT_SECONDS = 2 * 24 * 60 * 60


class SpendingStoppedError(AiStoppedError):
	pass


def assert_allowed() -> None:
	if reason := stop_reason():
		frappe.throw(reason, SpendingStoppedError)


def is_paid() -> bool:
	"""False on a site without a key, and with the local models of a developer."""
	return not claude_cli.is_enabled() and bool(settings.openrouter_key())


def stop_reason() -> str | None:
	"""Why no paid work may start now, or None."""
	if not is_paid():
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


def add(cost: float) -> None:
	key = today_key()
	frappe.cache.incrbyfloat(key, cost)
	frappe.cache.expire(key, KEPT_SECONDS)


def spent_today() -> float:
	# get_value cannot read a counter, and make_key adds the site.
	return float(frappe.cache.get(today_key()) or 0)  # nosemgrep


def today_key() -> bytes:
	return frappe.cache.make_key(f"{CACHE_KEY}:{today()}")

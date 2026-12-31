"""How far an import is, as one percentage over all its steps, and when it will probably end."""

from __future__ import annotations

from datetime import datetime
from time import monotonic

from frappe.utils import add_to_date, now_datetime

from wikify.engine import estimate
from wikify.jobs._util import publish_progress

# The share of the time that each step took in finished imports. The keys match the activity steps.
STEPS = {
	"read": (0, 25),
	"improve": (25, 90),
	"sections": (90, 93),
	"tags": (93, 97),
	"build": (97, 100),
}
# Reading is much faster than improving, so its speed alone says nothing about the end.
MIN_MEASURED = 35
# A smaller change than this is noise, and the screen would only flicker.
MIN_CHANGE_SECONDS = 15
MIN_CHANGE_SHARE = 0.15


class ImportProgress:
	def __init__(self, import_name: str, pages: int) -> None:
		self.import_name = import_name
		self.started = monotonic()
		self.percent = 0.0
		self.worked = 0.0
		self.expected_end: datetime | None = None
		page = estimate.for_one_page()
		self.estimate = page["seconds"] * pages if page and page["seconds"] else None

	def enter(self, step: str, label: str, kept: float = 0) -> None:
		"""Go to a step, or change its label. `kept` is the share that an earlier run did."""
		self._show(step, max(self.percent, position(step, kept)), label)

	def advance(self, step: str, share: float, label: str) -> None:
		percent = max(self.percent, position(step, share))
		self.worked += percent - self.percent
		self._show(step, percent, label)

	def _show(self, step: str, percent: float, label: str) -> None:
		self.percent = percent
		self.expected_end = self._expect_end()
		publish_progress(self.import_name, percent, label, step=step, expected_end=self.expected_end)

	def _expect_end(self) -> datetime | None:
		seconds = self._seconds_left()
		if seconds is None:
			return None
		now = now_datetime()
		end = add_to_date(now, seconds=seconds)
		if self.expected_end and self.expected_end > now:
			change = abs((end - self.expected_end).total_seconds())
			if change < max(MIN_CHANGE_SECONDS, seconds * MIN_CHANGE_SHARE):
				return self.expected_end
		return end

	def _seconds_left(self) -> float | None:
		"""Starts from past documents, and trusts the speed of this run more as more of it is done."""
		left = 100 - self.percent
		measured = (monotonic() - self.started) / self.worked if self.worked else None
		if self.estimate is None:
			return left * measured if measured and self.worked >= MIN_MEASURED else None
		if measured is None:
			return left * self.estimate / 100
		trust = self.worked / (self.worked + left)
		return left * (trust * measured + (1 - trust) * self.estimate / 100)


def position(step: str, share: float) -> float:
	start, end = STEPS[step]
	return start + (end - start) * share

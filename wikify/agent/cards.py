"""Text for the approval cards. A card shows plain text with its line breaks. Text from a page or
from the model is quoted on one line or marked line by line, so it cannot pass for the card's own."""

from __future__ import annotations

from difflib import SequenceMatcher

from frappe import _

CONTEXT = 40
MAX_COMPARED = 500_000
CLOSED_QUOTE = "\N{RIGHT SINGLE QUOTATION MARK}"


def quote(text: str) -> str:
	inner = " ".join(str(text or "").split()).replace("'", CLOSED_QUOTE)
	return f"'{inner}'"


def quote_all(texts: list[str]) -> str:
	return ", ".join(quote(text) for text in texts)


def bullets(lines: list[str]) -> str:
	return "\n".join(f"• {line}" for line in lines)


def marked(mark: str, text: str) -> list[str]:
	return [f"{mark} {line}" for line in text.splitlines()]


def diff(before: str, after: str) -> str:
	"""Every line that goes (-) and comes (+). Lines that stay are left out."""
	old, new = _without_shared_ends(before.splitlines(), after.splitlines())
	lines = []
	for removed, added in _changed_blocks(old, new):
		if len(removed) == len(added):
			pairs = [_near_change(*pair) for pair in zip(removed, added, strict=True) if pair[0] != pair[1]]
			removed, added = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
		lines += [f"- {line}" for line in removed] + [f"+ {line}" for line in added]
	return "\n".join(lines) or _("Only line breaks change.")


def _changed_blocks(old: list[str], new: list[str]) -> list[tuple[list[str], list[str]]]:
	if len(old) * len(new) > MAX_COMPARED:
		# SequenceMatcher needs minutes for a long page with many equal lines, and the card would be late.
		return [(old, new)]
	matches = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
	return [
		(old[old_from:old_to], new[new_from:new_to])
		for kind, old_from, old_to, new_from, new_to in matches
		if kind != "equal"
	]


def _without_shared_ends(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
	"""SequenceMatcher pairs the wrong lines when many are equal, such as the empty rows of a form."""
	start, end = _shared_ends(old, new)
	return old[start : len(old) - end], new[start : len(new) - end]


def _shared_ends(old: str | list[str], new: str | list[str]) -> tuple[int, int]:
	"""How many characters or lines both have in common at the start, and at the end."""
	shortest = min(len(old), len(new))
	start = next((i for i in range(shortest) if old[i] != new[i]), shortest)
	end = next((i for i in range(shortest - start) if old[-1 - i] != new[-1 - i]), shortest - start)
	return start, end


def _near_change(old: str, new: str) -> tuple[str, str]:
	"""Both lines without the far text they share, because a paragraph is often one long line."""
	start, end = _shared_ends(old, new)
	head, tail = max(start - CONTEXT, 0), max(end - CONTEXT, 0)

	def cut(line: str) -> str:
		return ("…" if head else "") + line[head : len(line) - tail] + ("…" if tail else "")

	return cut(old), cut(new)

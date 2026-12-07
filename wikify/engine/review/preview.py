"""A fix shown on its wiki page before it is applied: the page rendered with the fix,
and the blocks the fix adds, changes or removes wrapped so the review UI can mark them."""

from __future__ import annotations

import difflib
import re

from wiki.wiki.markdown import render_markdown

FENCE = re.compile(r"^\s*(`{3,}|~{3,})")


def preview_html(before: str | None, after: str) -> str:
	return render_markdown(marked(before or "", after))


def marked(before: str, after: str) -> str:
	"""`after` as markdown, with each new block wrapped as `added` and each block that
	only `before` had put back in place, wrapped as `removed`."""
	old, new = blocks(before), blocks(after)
	out = []
	# Spacing alone does not change how a block reads, so it does not count as a change.
	matcher = difflib.SequenceMatcher(None, keys(old), keys(new), autojunk=False)
	for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
		if tag == "equal":
			out += new[new_start:new_end]
			continue
		out += [wrap(block, "removed") for block in old[old_start:old_end]]
		out += [wrap(block, "added") for block in new[new_start:new_end]]
	return "\n\n".join(out)


def blocks(markdown: str) -> list[str]:
	"""Split on blank lines, keeping a fenced code block whole."""
	found, current, fence = [], [], None
	for line in markdown.splitlines():
		fence = next_fence(fence, line)
		if not line.strip() and fence is None:
			if current:
				found.append("\n".join(current))
				current = []
			continue
		current.append(line)
	if current:
		found.append("\n".join(current))
	return found


def keys(found: list[str]) -> list[str]:
	return [" ".join(block.split()) for block in found]


def wrap(block: str, change: str) -> str:
	# Blank lines inside the div let markdown-it parse the block as markdown, not raw HTML.
	return f'<div class="wikify-change" data-change="{change}">\n\n{closed(block)}\n\n</div>'


def closed(block: str) -> str:
	"""The block with an unclosed code fence closed, so it cannot swallow the closing div."""
	fence = None
	for line in block.splitlines():
		fence = next_fence(fence, line)
	return f"{block}\n{fence}" if fence else block


def next_fence(fence: str | None, line: str) -> str | None:
	"""The fence still open after `line`, given the one open before it."""
	match = FENCE.match(line)
	if match and fence is None:
		return match.group(1)[0] * 3
	if fence and line.strip().startswith(fence):
		return None
	return fence

"""Baseline parser: pymupdf4llm. Fast, local, no API key — the floor every other
parser must beat. Ported verbatim from the POC `parsers/pymupdf_parser.py`."""

from __future__ import annotations

import re

import pymupdf4llm

NAME = "pymupdf4llm"

_MARKER_RUN = re.compile(r"(?:\*\*|~~|`|_)+")
_MARKER = re.compile(r"\*\*|~~|`|_")
_TOKEN_END = re.compile(r"[^\s*_~`]+$")
_TOKEN_START = re.compile(r"[^\s*_~`]+")
_SPACES = re.compile(r"\s+")
_LINK = r"\[.*?\]\([^()\n]*\)"
# The order in which pymupdf4llm opens the styles of a span.
_OPENER = r"(?<!\S)(?=[*_~<`])(?:\*\*)?_?(?:~~)?(?:<u>)?(?:<mark>)?`?(?<=[*_~>`])(?=\S)"
_TAG = re.compile(r"\*\*|~~|</?\w+>|`|_")
_STYLED = re.compile(_OPENER)


def parse_page(pdf_path: str, page_no: int, page_text: str = "") -> str:
	"""Baseline markdown for a single 1-based page (pymupdf4llm uses 0-based)."""
	markdown = pymupdf4llm.to_markdown(pdf_path, pages=[page_no - 1], show_progress=False)
	markdown = close_linked_styles(markdown)
	return restore_cell_spaces(markdown, page_text) if page_text else markdown


def close_linked_styles(markdown: str) -> str:
	"""pymupdf4llm 2.3 drops the closing mark of a style after a link that continues it, so an
	underlined "a [b](c)" comes out as "<u>a [b](c)". Close the style after that link, or join
	it to the next span when that has the same style."""
	return "\n".join(_close_line(line) if "](" in line else line for line in markdown.split("\n"))


def _close_line(line: str) -> str:
	position = 0
	while styled := _STYLED.search(line, position):
		line, position = _close_style(line, _TAG.findall(styled.group()), styled.end())
	return line


def _close_style(line: str, marks: list[str], start: int) -> tuple[str, int]:
	"""The line with these marks closed, and the position to continue from."""
	tokens = re.compile(
		rf"(?P<link>{_LINK})|(?P<closer>(?<=\S){_closer_pattern(marks)}(?!\w))|<sup>|{_OPENER}"
	)
	unclosed, position = 0, start
	while token := tokens.search(line, position):
		if token["closer"]:
			# The outer marks stay open when only the inner ones close.
			still_open = marks[: -len(_TAG.findall(token["closer"]))]
			return _close_style(line, still_open, token.end()) if still_open else (line, token.end())
		if token["link"]:
			# A link that starts the style keeps its closing mark.
			if not unclosed and token.start() > start:
				unclosed = token.end()
			position = token.end()
		elif token.group() == "".join(marks) and token.start() == unclosed + 1:
			line = line[: token.start()] + line[token.end() :]
			unclosed, start, position = 0, token.start(), token.start()
		else:
			break
	if not unclosed:
		return line, token.start() if token else len(line)
	closer = "".join(_closing(mark) for mark in reversed(marks))
	return line[:unclosed] + closer + line[unclosed:], unclosed + len(closer)


def _closer_pattern(marks: list[str]) -> str:
	"""Matches the closing marks from the innermost outwards, all of them or only the first few."""
	pattern = ""
	for mark in marks:
		pattern = re.escape(_closing(mark)) + (f"(?:{pattern})?" if pattern else "")
	return pattern


def _closing(mark: str) -> str:
	return mark.replace("<", "</")


def restore_cell_spaces(markdown: str, page_text: str) -> str:
	"""pymupdf4llm (2.2 and older) strips the spaces around bold and italic spans in table
	cells, so "angry **with** a" comes out as "angry**with**a". Put a space back wherever
	the page's own text has one."""
	text = _SPACES.sub(" ", page_text)
	lines = markdown.split("\n")
	for index, line in enumerate(lines):
		if line.lstrip().startswith("|"):
			lines[index] = "|".join(_restore_cell(cell, text) for cell in line.split("|"))
	return "\n".join(lines)


def _restore_cell(cell: str, text: str) -> str:
	out, last, opened = [], 0, set()
	for run in _MARKER_RUN.finditer(cell):
		markers = _MARKER.findall(run.group())
		# A run closes spans first and then opens new ones; the space goes between the two.
		closers, opening = 0, False
		for marker in markers:
			if marker in opened:
				opened.discard(marker)
				if not opening:
					closers += 1
			else:
				opened.add(marker)
				opening = True
		start, end = run.span()
		left = _TOKEN_END.search(cell[:start])
		right = _TOKEN_START.match(cell, end)
		if not (left and right):
			continue
		left, right = left.group(), right.group()
		if f"{left} {right}" in text and f"{left}{right}" not in text:
			split = start + len("".join(markers[:closers]))
			out.append(cell[last:split] + " ")
			last = split
	out.append(cell[last:])
	return "".join(out)

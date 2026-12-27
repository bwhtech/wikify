"""Decide which sections become wiki pages; every other section folds into its nearest
page ancestor as an in-page heading. Generation mirrors sections 1:1, so this is where
wiki page granularity is set.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

import frappe

from wikify.engine import llm, settings, spend
from wikify.engine.loader.context import context_block
from wikify.engine.loader.sectionizer import PREAMBLE_TITLE, Section, _section_number
from wikify.engine.store import resolve_parent_indexes
from wikify.errors import AiStoppedError

FALLBACK_PAGE_NUMBER_DEPTH = 3
FALLBACK_PAGE_TREE_DEPTH = 1
FRAGMENT_WORDS = 40
STUB_WORDS = 15
LEADING_FRAGMENT_WORDS = 60
MIN_SPLIT_PART_WORDS = 150
MAX_PAGE_WORDS = 2500
MAX_PAGE_PDF_PAGES = 6
OWN_PAGE_WORDS = 150
OUTLINE_BATCH_LINES = 250

_LIST_ITEM_TITLE = re.compile(r"^(?:\d+[.)]?|[A-Za-z][.)]|[IVXivx]+[.)]|[Ss]tep\s+\d+[:.)]?)\s")

_PROMPT = (
	"You are planning how a PDF document becomes a wiki. Below is its section outline in "
	"document order, one section per line: index | depth | title | PDF pages | own words | "
	"words including subsections | child sections.\n\n"
	"Decide which sections start their own wiki page. Every other section is merged into its "
	"nearest ancestor page as an in-page heading, so no text is lost.\n"
	"- A wiki page is one coherent topic a reader would bookmark, mirroring how the document's "
	"own table of contents presents topics.\n"
	"- Sub-points fold into their parent topic: deeper numbering (e.g. 4.2.1.3 under 4.2.1), "
	"bold or unnumbered sub-headings, and list-like headings (e.g. 'Class I', 'Type 2', "
	"'1. Dosage').\n"
	"- Sections that start on the same PDF page and belong to the same parent topic should "
	"end up on the same wiki page.\n"
	"- Avoid tiny pages (under ~150 words including their subsections) unless the section is "
	"a standalone policy or topic.\n"
	"- Split a very long topic (over ~4000 words) only at its natural numbered sub-sections.\n"
	"- Numbered depth-1 sections are always pages; an unnumbered depth-1 fragment (a form label, a "
	"caption, a stray sentence) is not, and merges into the page before it. A section can only be a "
	"page if its parent is one.\n\n"
	'Respond ONLY as JSON: {"pages": [<indices of the sections that start their own wiki page>]}\n\n'
)


def plan_pages(sections: list[Section], project_context: str = "", use_llm: bool = False) -> list[Section]:
	parents = resolve_parent_indexes(sections)
	chosen = llm_pages(sections, parents, project_context) if use_llm else fallback_pages(sections, parents)
	pages, parents = enforce_invariants(sections, parents, chosen)
	return fold_sections(sections, parents, pages)


def tree_depths(parents: list[int | None]) -> list[int]:
	depths: list[int] = []
	for parent in parents:
		depths.append(0 if parent is None else depths[parent] + 1)
	return depths


def outline_numbers(sections: list[Section], parents: list[int | None]) -> list[tuple[int, ...] | None]:
	"""A heading's number only counts when it extends its nearest numbered ancestor's, so a
	list item like "1. Dosage" under 4.2.1 reads as unnumbered."""
	numbers: list[tuple[int, ...] | None] = []
	numbered_ancestor: list[int | None] = []
	for index, section in enumerate(sections):
		parent = parents[index]
		ancestor = None if parent is None else (parent if numbers[parent] else numbered_ancestor[parent])
		number = _section_number(section.title)
		if number and ancestor is not None:
			prefix = numbers[ancestor]
			if len(number) <= len(prefix) or number[: len(prefix)] != prefix:
				number = None
		numbers.append(number)
		numbered_ancestor.append(ancestor)
	return numbers


def fallback_pages(sections: list[Section], parents: list[int | None]) -> set[int]:
	numbers = outline_numbers(sections, parents)
	depths = tree_depths(parents)
	pages: set[int] = set()
	for index in range(len(sections)):
		number = numbers[index]
		has_numbered_ancestor = any(numbers[ancestor] for ancestor in ancestors(parents, index))
		if (
			parents[index] is None
			or (number and len(number) <= FALLBACK_PAGE_NUMBER_DEPTH)
			or (not number and not has_numbered_ancestor and depths[index] <= FALLBACK_PAGE_TREE_DEPTH)
		):
			pages.add(index)
	return pages


def ancestors(parents: list[int | None], index: int):
	parent = parents[index]
	while parent is not None:
		yield parent
		parent = parents[parent]


def enforce_invariants(
	sections: list[Section], parents: list[int | None], chosen: set[int]
) -> tuple[set[int], list[int | None]]:
	numbers = outline_numbers(sections, parents)
	child_counts = Counter(parent for parent in parents if parent is not None)
	pages: set[int] = set()
	for index, parent in enumerate(parents):
		if parent is None:
			words = len(sections[index].markdown.split())
			fragment = index not in child_counts and words < FRAGMENT_WORDS
			leading_fragment = (
				index == 0
				and len(sections) > 1
				and index not in child_counts
				and not numbers[index]
				and words < LEADING_FRAGMENT_WORDS
			)
			if not leading_fragment and (index == 0 or numbers[index] or (index in chosen and not fragment)):
				pages.add(index)
		elif index in chosen and parent in pages:
			pages.add(index)
	if not pages:
		pages = pdf_page_openers(sections, parents)
	pages = add_numbered_siblings(parents, numbers, pages)
	pages, parents = split_long_pages(sections, parents, numbers, pages)
	pages, parents = keep_sibling_order(sections, parents, numbers, pages)
	pages, parents = keep_pdf_pages_whole(sections, parents, numbers, pages)
	child_counts = Counter(parent for parent in parents if parent is not None)
	pages = {
		index
		for index in pages
		if parents[index] is None
		or index in child_counts
		or (sections[index].markdown.strip() and child_counts[parents[index]] > 1)
	}
	return pages or {0}, parents


def pdf_page_openers(sections: list[Section], parents: list[int | None]) -> set[int]:
	openers = {
		index
		for index, parent in enumerate(parents)
		if index and parent is None and (index == 1 or opens_pdf_page(sections, index))
	}
	return openers if len(openers) > 1 else set()


def add_numbered_siblings(
	parents: list[int | None], numbers: list[tuple[int, ...] | None], pages: set[int]
) -> set[int]:
	"""Numbered siblings are pages alike: once most of them are, the rest follow."""
	numbered_children: dict[int, list[int]] = defaultdict(list)
	for index, parent in enumerate(parents):
		if parent is not None and numbers[index]:
			numbered_children[parent].append(index)
	pages = set(pages)
	for parent in sorted(numbered_children):
		siblings = numbered_children[parent]
		if parent in pages and 2 * len(pages.intersection(siblings)) > len(siblings):
			pages.update(siblings)
	return pages


def keep_sibling_order(
	sections: list[Section], parents: list[int | None], numbers: list[tuple[int, ...] | None], pages: set[int]
) -> tuple[set[int], list[int | None]]:
	"""A numbered sibling after a page must not fold into the parent, which would show it before that
	page: it becomes a page, or joins the last page before it when it is a stub or a list-item fragment."""
	parents = list(parents)
	subtree_words = [len(section.markdown.split()) for section in sections]
	for index in reversed(range(len(sections))):
		if parents[index] is not None:
			subtree_words[parents[index]] += subtree_words[index]
	numbered_children: dict[int, list[int]] = defaultdict(list)
	for index, parent in enumerate(parents):
		if parent in pages and numbers[index]:
			numbered_children[parent].append(index)
	pages = set(pages)
	for siblings in numbered_children.values():
		previous_page = None
		for sibling in siblings:
			if sibling in pages:
				previous_page = sibling
			elif previous_page is not None and (
				subtree_words[sibling] >= FRAGMENT_WORDS
				or (
					(subtree_words[sibling] >= STUB_WORDS or opens_pdf_page(sections, sibling))
					and not _LIST_ITEM_TITLE.match(sections[sibling].title)
				)
			):
				pages.add(sibling)
				previous_page = sibling
			elif previous_page is not None:
				parents[sibling] = max(page for page in pages if page < sibling)
	return pages, parents


def keep_pdf_pages_whole(
	sections: list[Section], parents: list[int | None], numbers: list[tuple[int, ...] | None], pages: set[int]
) -> tuple[set[int], list[int | None]]:
	"""A short section that shares a PDF page joins the wiki page before it, unless that makes the page too
	long to read in one scroll. A numbered section long enough to stand alone keeps its own page."""
	parents = list(parents)
	page_parents = {parents[page] for page in pages}
	words: Counter[int] = Counter()
	last_pdf_page: dict[int, int] = {}
	for index, owner in enumerate(page_owners(parents, pages)):
		if owner is not None:
			words[owner] += len(sections[index].markdown.split())
			last_pdf_page[owner] = max(last_pdf_page.get(owner, 0), sections[index].page_end)
	pages = set(pages)
	for index in sorted(pages):
		if (
			parents[index] is None
			or index in page_parents
			or (numbers[index] and words[index] >= OWN_PAGE_WORDS)
			or opens_pdf_page(sections, index)
		):
			continue
		target = max((page for page in pages if page < index), default=None)
		if target is None:
			continue
		joined_pdf_pages = max(last_pdf_page[target], last_pdf_page[index]) - sections[target].page_start + 1
		if words[target] + words[index] > MAX_PAGE_WORDS or joined_pdf_pages > MAX_PAGE_PDF_PAGES:
			continue
		pages.discard(index)
		parents[index] = target
		words[target] += words[index]
		last_pdf_page[target] = max(last_pdf_page[target], last_pdf_page[index])
	return pages, parents


def page_owners(parents: list[int | None], pages: set[int]) -> list[int | None]:
	owners: list[int | None] = []
	for index, parent in enumerate(parents):
		if index in pages:
			owners.append(index)
		elif parent is not None:
			owners.append(owners[parent])
		else:
			owners.append(owners[-1] if owners else None)
	return owners


def opens_pdf_page(sections: list[Section], index: int) -> bool:
	page_start = sections[index].page_start
	for earlier in reversed(sections[:index]):
		if earlier.page_end < page_start:
			return True
		if earlier.markdown.strip():
			return False
	return True


def split_long_pages(
	sections: list[Section], parents: list[int | None], numbers: list[tuple[int, ...] | None], pages: set[int]
) -> tuple[set[int], list[int | None]]:
	"""A page too long to read in one scroll is split at its numbered children, recursively; tiny
	children stay folded. Without numbered children it splits at its sub-headings instead."""
	parents = list(parents)
	children: dict[int, list[int]] = defaultdict(list)
	subtree_words = [len(section.markdown.split()) for section in sections]
	for index in reversed(range(len(sections))):
		parent = parents[index]
		if parent is not None:
			children[parent].insert(0, index)
			subtree_words[parent] += subtree_words[index]
	pages = set(pages)
	queue = sorted(pages)
	while queue:
		page = queue.pop(0)
		folded, pending = [], [page]
		while pending:
			index = pending.pop()
			folded.append(index)
			pending.extend(child for child in children[index] if child not in pages)
		words = sum(len(sections[index].markdown.split()) for index in folded)
		pdf_pages = max(sections[index].page_end for index in folded) - sections[page].page_start + 1
		if words <= MAX_PAGE_WORDS and pdf_pages <= MAX_PAGE_PDF_PAGES:
			continue
		split = [
			child
			for child in children[page]
			if numbers[child] and child not in pages and subtree_words[child] >= FRAGMENT_WORDS
		]
		if not split:
			for part in heading_parts(sections, children[page], subtree_words):
				split.append(part[0])
				for member in part[1:]:
					parents[member] = part[0]
					children[part[0]].append(member)
				children[page] = [child for child in children[page] if child not in part[1:]]
		pages.update(split)
		queue.extend(split)
	return pages, parents


def heading_parts(sections: list[Section], children: list[int], subtree_words: list[int]) -> list[list[int]]:
	"""Runs of children that each start at a sub-heading and hold at least MIN_SPLIT_PART_WORDS; a
	tiny run joins the run before it, or the run after it when it is a bare heading. A title the
	document repeats, or a stack of bare headings, is a form letterhead, never a part's title."""
	title_counts = Counter(section.title.lower() for section in sections)
	bare = [not sections[child].markdown.strip() for child in children]
	starts = [
		child
		for position, child in enumerate(children)
		if not _LIST_ITEM_TITLE.match(sections[child].title)
		and title_counts[sections[child].title.lower()] == 1
		and not in_bare_stack(bare, position)
	]
	if len(starts) < 2:
		starts = children
	parts: list[list[int]] = []
	for child in children:
		if child in starts:
			parts.append([child])
		elif parts:
			parts[-1].append(child)
	merged: list[list[int]] = []
	carried: list[int] = []
	for part in parts:
		part = carried + part
		carried = []
		if sum(subtree_words[child] for child in part) >= MIN_SPLIT_PART_WORDS:
			merged.append(part)
		elif merged and sections[part[0]].markdown.strip():
			merged[-1].extend(part)
		else:
			carried = part
	if carried and merged:
		merged[-1].extend(carried)
	elif carried:
		merged.append(carried)
	return merged if len(merged) > 1 else []


def in_bare_stack(bare: list[bool], position: int) -> bool:
	before = position > 0 and bare[position - 1]
	after = position + 1 < len(bare) and bare[position + 1]
	return bare[position] and (before or after)


def fold_sections(sections: list[Section], parents: list[int | None], pages: set[int]) -> list[Section]:
	owner: dict[int, int] = {}
	depth_below_page: dict[int, int] = {}
	page_parents = {parents[index] for index in pages}
	leading: list[str] = []
	leading_sections: set[int] = set()
	for index, section in enumerate(sections):
		if index in pages:
			owner[index], depth_below_page[index] = index, 0
			if leading and index not in page_parents:
				section.markdown = "\n\n".join(part for part in (*leading, section.markdown.strip()) if part)
				section.page_start = min(section.page_start, sections[0].page_start)
				leading = []
			continue
		parent = parents[index]
		if (parent is None and index - 1 not in owner) or parent in leading_sections:
			title = "" if section.title == PREAMBLE_TITLE else f"**{section.title}**"
			leading.extend(part for part in (title, section.markdown.strip()) if part)
			leading_sections.add(index)
			continue
		if parent is None:
			owner[index], depth_below_page[index] = owner[index - 1], 1
		else:
			owner[index], depth_below_page[index] = owner[parent], depth_below_page[parent] + 1
		page = sections[owner[index]]
		heading = f"{'#' * min(6, depth_below_page[index] + 1)} {section.title}"
		page.markdown = "\n\n".join(
			part for part in (page.markdown.strip(), heading, section.markdown.strip()) if part
		)
		page.page_end = max(page.page_end, section.page_end)
	return [section for index, section in enumerate(sections) if index in pages]


def llm_pages(sections: list[Section], parents: list[int | None], project_context: str) -> set[int]:
	chosen: set[int] = set()
	for batch in outline_batches(parents):
		spend.assert_allowed()
		chosen |= ask_for_pages(sections, parents, batch, project_context)
	return chosen


def outline_batches(parents: list[int | None]) -> list[list[int]]:
	chapters: list[list[int]] = []
	for index, parent in enumerate(parents):
		if parent is None:
			chapters.append([])
		chapters[-1].append(index)
	batches: list[list[int]] = []
	for chapter in chapters:
		if batches and len(batches[-1]) + len(chapter) <= OUTLINE_BATCH_LINES:
			batches[-1].extend(chapter)
		else:
			batches.append(list(chapter))
	return batches


def format_outline(sections: list[Section], parents: list[int | None], batch: list[int]) -> str:
	depths = tree_depths(parents)
	own_words = [len(section.markdown.split()) for section in sections]
	total_words = list(own_words)
	child_counts = [0] * len(sections)
	for index in reversed(range(len(sections))):
		parent = parents[index]
		if parent is not None:
			total_words[parent] += total_words[index]
			child_counts[parent] += 1
	lines = []
	for index in batch:
		section = sections[index]
		fields = (
			index,
			depths[index] + 1,
			section.title,
			f"p{section.page_start}-{section.page_end}",
			own_words[index],
			total_words[index],
			child_counts[index],
		)
		lines.append("  " * depths[index] + " | ".join(str(field) for field in fields))
	return "\n".join(lines)


def ask_for_pages(
	sections: list[Section], parents: list[int | None], batch: list[int], project_context: str
) -> set[int]:
	prompt = (
		context_block(project_context) + _PROMPT + "OUTLINE:\n" + format_outline(sections, parents, batch)
	)
	try:
		response = llm.chat_completion(
			settings.get("outline_model"),
			[{"role": "user", "content": prompt}],
			label="page_plan",
			response_format={"type": "json_object"},
			max_tokens=4096,
			timeout=300,
		)
		pages = json.loads(response["choices"][0]["message"]["content"] or "{}").get("pages")
		if isinstance(pages, str):
			# The Claude CLI backend's open object schema returns the list JSON-encoded.
			pages = json.loads(pages)
	except AiStoppedError:
		raise
	except Exception:
		frappe.log_error(title="Wikify page plan failed")
		pages = None
	batch_indexes = set(batch)
	if not isinstance(pages, list):
		return fallback_pages(sections, parents) & batch_indexes
	return {index for index in pages if type(index) is int and index in batch_indexes}

"""Wiki generation (Slice 7) — project an approved Source Section tree into a Frappe
Wiki Space as a 1:1 mirror of `Wiki Document` rows, then rewrite internal page-number
references into wiki links.

Two boundary changes from the POC `loader/wiki.build_wiki`:

  - **Structure-preserving, not the L1 collapse.** The POC had no user-arranged tree, so
    it folded everything under each L1 ancestor into one page. We now have an approved,
    editable Source Section tree, so we mirror it node-for-node — groups → sidebar
    folders, leaves → pages — using the structure the user curated.
  - **Target is `Wiki Document`** (the live NestedSet model), created the way the wiki app
    itself does (`is_group`/`content`/`parent_wiki_document`/`sort_order`). Legacy
    `Wiki Page` is hard-deprecated.

The job is idempotent: each Source Section tracks its `wiki_document`, so regeneration
**updates** existing pages, **creates** newly-included ones, and **deletes** sections
now excluded or removed from the tree — never blind-duplicates. Run order:

  resolve/create space → pick the root group (the space's own root when the document
  has the space to itself, else a per-document folder) → sweep stale pages →
  pass 1 (structure) → pass 2 (link rewrite) → status Wiki-Generated.
"""

from __future__ import annotations

from collections.abc import Callable

import frappe
from frappe.utils.nestedset import get_descendants_of

from wikify.engine import store
from wikify.engine.loader.wiki import rewrite_page_refs, slugify
from wikify.engine.refs import smallest_covering

DATA_MAX_LENGTH = 140
OVERVIEW_TITLE = "Overview"
CONTENTS_TITLE = "Contents"
PRINTED_CONTENTS_TITLES = {"contents", "table of contents"}


def _upsert_wiki_document(
	existing: str | None,
	*,
	title: str,
	content: str,
	is_group: bool,
	parent: str | None,
	route: str,
	slug: str,
	sort_order: int | None = None,
):
	"""Create or update a Wiki Document, returning the saved doc.

	`route`/`slug` are set explicitly (the wiki controller only auto-derives them when
	empty), so renames and reparents recompute deterministically. Pages start as an
	unpublished draft; `publish_wiki` makes them visible."""
	if existing and frappe.db.exists("Wiki Document", existing):
		doc = frappe.get_doc("Wiki Document", existing)
	else:
		doc = frappe.new_doc("Wiki Document")
	doc.title = title
	doc.is_group = 1 if is_group else 0
	doc.is_published = 0
	doc.parent_wiki_document = parent
	doc.content = content
	doc.slug = slug
	doc.route = route
	if sort_order is not None:
		doc.sort_order = sort_order
	if doc.is_new():
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)
	return doc


def _resolve_or_create_space(wiki_space: str | None, new_space: dict | None):
	"""Return a Wiki Space doc — an existing one by name, or a freshly created one
	with its `root_group`."""
	if wiki_space:
		return frappe.get_doc("Wiki Space", wiki_space)
	if not new_space or not (new_space.get("space_name") and new_space.get("route")):
		frappe.throw("Provide an existing wiki_space or a new_space with space_name + route.")
	space = frappe.new_doc("Wiki Space")
	space.space_name = new_space["space_name"]
	space.route = new_space["route"].strip().strip("/")
	space.is_published = 0
	# The Wiki app inserts a missing root group with permission checks on, and Wikify roles hold no Wiki role.
	root_group = frappe.get_doc(
		{
			"doctype": "Wiki Document",
			"title": f"{space.space_name} [Root Group]",
			"route": f"/{space.route}",
			"is_group": 1,
			"content": "[root_group]",
		}
	).insert(ignore_permissions=True)
	space.root_group = root_group.name
	space.insert(ignore_permissions=True)
	return space


def bounded_route(prefix: str, title: str, identifier: str) -> tuple[str, str]:
	budget = DATA_MAX_LENGTH - len(prefix) - len(identifier) - 2
	slug = slugify(title)[:budget].strip("-") if budget > 0 else ""
	slug = f"{slug}-{identifier}" if slug else identifier
	return f"{prefix}/{slug}", slug


def overview_route(prefix: str, section_name: str) -> tuple[str, str]:
	return bounded_route(prefix, OVERVIEW_TITLE, section_name)


def contents_route(prefix: str, source_document: str) -> tuple[str, str]:
	return bounded_route(prefix, CONTENTS_TITLE, source_document)


def has_own_body(section: dict) -> bool:
	return bool(section["is_group"] and (section["markdown"] or "").strip())


class _WikiGenerator:
	"""Projects one approved Source Document tree into a Wiki Space (see module doc)."""

	def __init__(
		self,
		source_document: str,
		*,
		wiki_space: str | None,
		new_space: dict | None,
		progress_cb: Callable[[int, int], None] | None,
		stage_cb: Callable[[str], None] | None,
	):
		self.sd = frappe.get_doc("Source Document", source_document)
		self.space = _resolve_or_create_space(wiki_space, new_space)
		self.owns_space = not wiki_space or self.sd.wiki_root_group == self.space.root_group
		self.progress_cb = progress_cb
		self.stage_cb = stage_cb
		self.sections = store.get_sections_for_wiki(source_document)
		self.by_name = {s["name"]: s for s in self.sections}
		self.included = [s for s in self.sections if s["include_in_wiki"]]
		self.wiki_name: dict[str, str] = {}  # section name → wiki document name
		self.wiki_route: dict[str, str] = {}  # section name → wiki route
		self.page_name: dict[str, str] = {}  # section name → wiki document showing its content
		self.page_route: dict[str, str] = {}
		self.content: dict[str, str] = {}  # section name → content written
		self.deleted = 0
		self.links = 0

	def run(self) -> dict:
		self._ensure_root_group()
		self._stage("Preparing wiki space")
		self._sweep_stale()
		self._stage("Building wiki pages")
		self._build_structure()
		self._rollup_empty_groups()
		self._add_contents()
		self._stage("Resolving page references")
		self._rewrite_links()
		store.set_document_wiki(self.sd.name, self.space.name, self.root_group.name, status="Wiki-Generated")
		return self._summary()

	def _stage(self, label: str) -> None:
		if self.stage_cb:
			self.stage_cb(label)

	def _ensure_root_group(self) -> None:
		if self.owns_space:
			self.root_group = frappe.get_doc("Wiki Document", self.space.root_group)
			self.route_prefix = self.space.route
		else:
			route, slug = bounded_route(self.space.route, self.sd.title, self.sd.name)
			self.root_group = _upsert_wiki_document(
				self.sd.wiki_root_group if self.sd.wiki_space == self.space.name else None,
				title=self.sd.title,
				content="",
				is_group=True,
				parent=self.space.root_group,
				route=route,
				slug=slug,
			)
			self.route_prefix = self.root_group.route
		if self.sd.wiki_space != self.space.name or self.sd.wiki_root_group != self.root_group.name:
			store.set_document_wiki(self.sd.name, self.space.name, self.root_group.name)

	def _sweep_stale(self) -> None:
		"""Delete leftover pages BEFORE building (so renamed/recreated routes don't collide).

		Keep the root group + every page an included section still links to; delete the
		rest under the root group deepest-first (NestedSet needs leaves gone first).
		"""
		kept = {self.root_group.name}
		if self._needs_contents():
			kept |= set(
				frappe.get_all(
					"Wiki Document",
					filters={"route": contents_route(self.route_prefix, self.sd.name)[0], "is_group": 0},
					pluck="name",
				)
			)
		kept |= {s["wiki_document"] for s in self.included if s["wiki_document"]}
		overview_routes = [
			overview_route(self.route_prefix, s["name"])[0]
			for s in self.included
			if s["wiki_document"] and has_own_body(s)
		]
		if overview_routes:
			kept |= set(
				frappe.get_all(
					"Wiki Document",
					filters={"route": ["in", overview_routes], "is_group": 0},
					pluck="name",
				)
			)
		descendants = get_descendants_of("Wiki Document", self.root_group.name, ignore_permissions=True)
		stale = (
			frappe.get_all(
				"Wiki Document",
				filters={"name": ["in", [d for d in descendants if d not in kept]]},
				order_by="lft desc",
				pluck="name",
			)
			if descendants
			else []
		)
		for name in stale:
			frappe.delete_doc("Wiki Document", name, ignore_permissions=True, force=True)
		# Clear wiki_document on sections no longer included (their page was swept).
		for s in self.sections:
			if not s["include_in_wiki"] and s["wiki_document"]:
				store.set_section_wiki_document(s["name"], None)
		self.deleted = len(stale)

	def _parent_for(self, section: dict) -> str:
		parent = section["parent_source_section"]
		anc = self.by_name.get(parent) if parent else None
		while anc is not None:
			if anc["name"] in self.wiki_name:
				return self.wiki_name[anc["name"]]
			anc = self.by_name.get(anc["parent_source_section"]) if anc["parent_source_section"] else None
		return self.root_group.name

	@staticmethod
	def _content_for(section: dict) -> str:
		md = (section["markdown"] or "").strip()
		if md:
			return md
		return "" if section["is_group"] else f"# {section['title']}\n"

	def _build_structure(self) -> None:
		sort_counter: dict[str, int] = {self.root_group.name: 1 if self._needs_contents() else 0}
		total = len(self.included)
		for i, s in enumerate(self.included):
			parent_name = self._parent_for(s)
			route, slug = bounded_route(self.route_prefix, s["title"], s["name"])
			order = sort_counter.get(parent_name, 0)
			sort_counter[parent_name] = order + 1
			content = self._content_for(s)
			doc = _upsert_wiki_document(
				s["wiki_document"],
				title=s["title"],
				content="" if has_own_body(s) else content,
				is_group=bool(s["is_group"]),
				parent=parent_name,
				route=route,
				slug=slug,
				sort_order=order,
			)
			self.wiki_name[s["name"]] = doc.name
			self.wiki_route[s["name"]] = doc.route
			self.page_name[s["name"]] = doc.name
			self.page_route[s["name"]] = doc.route
			self.content[s["name"]] = content
			store.set_section_wiki_document(s["name"], doc.name)
			if has_own_body(s):
				self._add_overview(s, doc)
				sort_counter[doc.name] = 1
			if self.progress_cb:
				self.progress_cb(i + 1, total)

	def _add_overview(self, section: dict, group) -> None:
		"""The live wiki redirects a group to its first page, so a group's own text would
		never be shown; it goes on an Overview page sorted first instead."""
		route, slug = overview_route(self.route_prefix, section["name"])
		existing = frappe.db.get_value("Wiki Document", {"route": route, "is_group": 0}, "name")
		doc = _upsert_wiki_document(
			existing,
			title=OVERVIEW_TITLE,
			content=self.content[section["name"]],
			is_group=False,
			parent=group.name,
			route=route,
			slug=slug,
			sort_order=0,
		)
		self.page_name[section["name"]] = doc.name
		self.page_route[section["name"]] = doc.route

	def _rollup_empty_groups(self) -> None:
		"""Give container pages (groups with no own body) a Contents list linking to their
		direct children, so a section landing page renders links instead of a bare heading.
		Runs after the build pass, when every child route is known."""
		children_of: dict[str, list] = {}
		for s in self.included:
			if s["parent_source_section"]:
				children_of.setdefault(s["parent_source_section"], []).append(s)
		for s in self.included:
			if not s["is_group"] or (s["markdown"] or "").strip():
				continue  # leaf, or a group that has its own body
			kids = children_of.get(s["name"], [])
			if not kids:
				continue
			toc = "## Contents\n\n" + "".join(
				f"- [{k['title']}](/{self.wiki_route[k['name']]})\n" for k in kids
			)
			self.content[s["name"]] = toc
			frappe.db.set_value(
				"Wiki Document", self.wiki_name[s["name"]], "content", toc, update_modified=False
			)

	def _needs_contents(self) -> bool:
		return bool(self.included) and not any(
			s["title"].strip().lower() in PRINTED_CONTENTS_TITLES for s in self.included
		)

	def _add_contents(self) -> None:
		"""The PDF printed no contents pages, so the space gets one built from the section tree."""
		if not self._needs_contents():
			return
		depth: dict[str, int] = {}
		lines = []
		for s in self.included:
			parent = self.by_name.get(s["parent_source_section"])
			while parent is not None and parent["name"] not in depth:
				parent = self.by_name.get(parent["parent_source_section"])
			depth[s["name"]] = depth[parent["name"]] + 1 if parent else 0
			pages = (
				f"p. {s['page_start']}"
				if s["page_end"] in (None, s["page_start"])
				else f"pp. {s['page_start']}-{s['page_end']}"
			)
			lines.append(
				f"{'  ' * depth[s['name']]}- [{s['title']}](/{self.wiki_route[s['name']]}) — {pages}\n"
			)
		route, slug = contents_route(self.route_prefix, self.sd.name)
		doc = _upsert_wiki_document(
			frappe.db.get_value("Wiki Document", {"route": route, "is_group": 0}, "name"),
			title=CONTENTS_TITLE,
			# The page title already says Contents, so the body is only the list.
			content="".join(lines),
			is_group=False,
			parent=self.root_group.name,
			route=route,
			slug=slug,
		)
		frappe.db.set_value("Wiki Document", doc.name, "sort_order", 0, update_modified=False)

	def _route_for_page(self, n: int) -> str | None:
		"""Smallest-span included section whose PDF page range contains n → its route."""
		best = smallest_covering(self.included, n)
		return self.wiki_route[best["name"]] if best else None

	def _rewrite_links(self) -> None:
		"""Pass 2: every target exists now, so "page N" refs resolve to wiki links."""
		page_count = self.sd.page_count or 10**9
		for s in self.included:
			new_md, links = rewrite_page_refs(
				self.content[s["name"]],
				page_count,
				self._route_for_page,
				current_route=self.page_route[s["name"]],
			)
			if links:
				frappe.db.set_value(
					"Wiki Document", self.page_name[s["name"]], "content", new_md, update_modified=False
				)
				self.links += links

	def _summary(self) -> dict:
		return {
			"space": self.space.name,
			"space_route": self.space.route,
			"root_group": self.root_group.name,
			"pages": sum(1 for s in self.included if not s["is_group"]),
			"groups": sum(1 for s in self.included if s["is_group"]),
			"deleted": self.deleted,
			"links": self.links,
		}


def generate_wiki(
	source_document: str,
	*,
	wiki_space: str | None = None,
	new_space: dict | None = None,
	progress_cb: Callable[[int, int], None] | None = None,
	stage_cb: Callable[[str], None] | None = None,
) -> dict:
	"""Generate (or regenerate) a Source Document's wiki under the chosen space.

	Returns `{space, space_route, root_group, pages, groups, deleted, links}`.
	"""
	return _WikiGenerator(
		source_document,
		wiki_space=wiki_space,
		new_space=new_space,
		progress_cb=progress_cb,
		stage_cb=stage_cb,
	).run()


def count_wiki_pages(wiki_space: str) -> int:
	"""Counts like the Wiki app: groups and external links are not pages."""
	root_group = frappe.db.get_value("Wiki Space", wiki_space, "root_group")
	names = get_descendants_of("Wiki Document", root_group, ignore_permissions=True)
	filters = {"name": ["in", names], "is_group": 0, "is_external_link": 0}
	return frappe.db.count("Wiki Document", filters) if names else 0


def publish_wiki(wiki_space: str) -> int:
	"""Publish a draft Wiki Space and every page under it. Returns the page count."""
	space = frappe.get_doc("Wiki Space", wiki_space)
	names = get_descendants_of("Wiki Document", space.root_group, ignore_permissions=True)
	for name in names:
		doc = frappe.get_doc("Wiki Document", name)
		if not doc.is_published:
			doc.is_published = 1
			doc.save(ignore_permissions=True)
	space.is_published = 1
	space.save(ignore_permissions=True)
	return count_wiki_pages(wiki_space)


def link_page_refs(source_document: str, content: str, current_route: str | None) -> str:
	"""Turn "page N" mentions into links to the wiki page covering N, as generation does."""
	sections = [
		s for s in store.get_sections_for_wiki(source_document) if s["include_in_wiki"] and s["wiki_document"]
	]
	routes = dict(
		frappe.get_all(
			"Wiki Document",
			filters={"name": ["in", [s["wiki_document"] for s in sections] or [""]]},
			fields=["name", "route"],
			as_list=True,
		)
	)

	def route_for_page(n: int) -> str | None:
		best = smallest_covering(sections, n)
		return routes.get(best["wiki_document"]) if best else None

	page_count = frappe.db.get_value("Source Document", source_document, "page_count")
	return rewrite_page_refs(content, page_count or 10**9, route_for_page, current_route=current_route)[0]

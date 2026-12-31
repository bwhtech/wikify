# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.website.utils import cleanup_page_name

from wikify.rag.events import queue_project_rebuild

MAX_SLUG_LENGTH = 60
SUFFIX_LENGTH = 4


class WikifyProject(Document):
	def autoname(self) -> None:
		self.name = free_project_slug(self.project_name)

	def after_rename(self, old: str, new: str, merge: bool = False) -> None:
		# The search index stores the project name, so clear the old one and fill the new one.
		for project in (old, new):
			queue_project_rebuild(project)

	def on_trash(self) -> None:
		count = frappe.db.count("Wikify Import", {"project": self.name})
		if count:
			frappe.throw(
				_("Move or delete this project's {0} import(s) first.").format(count),
				title=_("Project not empty"),
			)


def free_project_slug(project_name: str | None) -> str:
	slug = name = project_slug(project_name or "") or "project"
	while frappe.db.exists("Wikify Project", name):
		name = f"{slug}-{frappe.generate_hash(length=SUFFIX_LENGTH)}"
	return name


def project_slug(project_name: str) -> str:
	# Frappe keeps a backslash, which a browser turns into a slash in the URL.
	return cleanup_page_name(project_name.replace("\\", " "))[:MAX_SLUG_LENGTH].strip("-")

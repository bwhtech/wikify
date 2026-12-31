# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import unicodedata

import frappe
from frappe import _
from frappe.model.document import Document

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
	"""Keep the letters of every script: a Hindi name must not end up empty."""
	text = "".join(slug_character(character) for character in project_name.lower())
	return "-".join(text.split())[:MAX_SLUG_LENGTH].rstrip("-")


def slug_character(character: str) -> str:
	category = unicodedata.category(character)
	if category == "Cf" or character in "'\u2019":
		return ""
	# M covers the vowel signs of Indic scripts, which `\w` leaves out.
	return character if category[0] in "LMN" else " "

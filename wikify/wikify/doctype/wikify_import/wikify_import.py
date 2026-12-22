# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt

from __future__ import annotations

import io

import frappe
import pymupdf
from frappe import _
from frappe.model.document import Document
from frappe.utils.file_manager import save_file
from PIL import Image

from wikify.api.permission import assert_readable_file
from wikify.categories import project_defaults

RUNNING_STATUSES = ("Processing",)
THUMBNAIL_WIDTH = 480
# The jobs trust these, and even delete the Source Document they point at.
PIPELINE_FIELDS = ("pdf", "status", "source_document", "wiki_space")


class WikifyImport(Document):
	def before_insert(self) -> None:
		own = {row.filter for row in self.categories}
		self.extend("categories", [row for row in project_defaults(self.project) if row.filter not in own])

	def validate(self) -> None:
		if self.flags.ignore_permissions or "System Manager" in frappe.get_roles():
			return
		if self.is_new():
			assert_readable_file(self.pdf)
		before = self.get_doc_before_save() or frappe._dict(pdf=self.pdf, status="Processing")
		if any((self.get(field) or None) != (before.get(field) or None) for field in PIPELINE_FIELDS):
			frappe.throw(
				_("The PDF, status and wiki of a document cannot be changed here."), frappe.PermissionError
			)

	def after_insert(self) -> None:
		update_import_count(self.project)
		self.make_thumbnail()

	def make_thumbnail(self) -> None:
		# A broken PDF still imports; the parse job reports it properly.
		try:
			pdf_path = frappe.get_doc("File", {"file_url": self.pdf}).get_full_path()
			webp = render_thumbnail(pdf_path)
		except Exception:
			frappe.log_error(f"Thumbnail failed for {self.name}")
			return
		file_doc = save_file(
			f"{self.name}-thumbnail.webp", webp, self.doctype, self.name, df="thumbnail", is_private=1
		)
		self.db_set("thumbnail", file_doc.file_url)

	def on_trash(self) -> None:
		if self.status in RUNNING_STATUSES:
			frappe.throw(
				_("{0} is still {1}. Delete it once the job finishes.").format(
					frappe.bold(self.import_title), self.status.lower()
				),
				title=_("Cannot delete"),
			)
		frappe.db.delete("Import Log Entry", {"import": self.name})
		if self.source_document:
			frappe.delete_doc("Source Document", self.source_document, ignore_permissions=True, force=True)
		update_import_count(self.project, excluding=self.name)


def update_import_count(project: str | None, excluding: str | None = None) -> None:
	if not project:
		return
	filters = {"project": project}
	if excluding:
		filters["name"] = ["!=", excluding]
	frappe.db.set_value("Wikify Project", project, "import_count", frappe.db.count("Wikify Import", filters))


def render_thumbnail(pdf_path: str) -> bytes:
	with pymupdf.open(pdf_path) as document:
		page = document[0]
		scale = THUMBNAIL_WIDTH / page.rect.width
		pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
	image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
	buffer = io.BytesIO()
	image.save(buffer, "WEBP", quality=80)
	return buffer.getvalue()

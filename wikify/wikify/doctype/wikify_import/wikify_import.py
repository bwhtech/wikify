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

from wikify.categories import project_defaults
from wikify.jobs.cancel import is_stopping
from wikify.source_pdf import assert_importable, attach_to_import, find_import_file

RUNNING_STATUSES = ("Processing",)
THUMBNAIL_WIDTH = 480
THUMBNAIL_MAX_HEIGHT = 960
# The jobs trust these, and even delete the Source Document they point at.
PIPELINE_FIELDS = ("pdf", "status", "source_document", "wiki_space")


class WikifyImport(Document):
	def before_insert(self) -> None:
		# The unique index allows many NULL keys, but only one empty key.
		self.request_key = self.request_key or None
		own = {row.filter for row in self.categories}
		self.extend("categories", [row for row in project_defaults(self.project) if row.filter not in own])

	def validate(self) -> None:
		if self.flags.ignore_permissions:
			return
		before = self.get_doc_before_save() or frappe._dict()
		if self.project != before.project:
			self.assert_project_access(before.project)
		if self.pdf and self.pdf != before.pdf:
			assert_importable(self.pdf)
		if "System Manager" not in frappe.get_roles():
			self.assert_pipeline_fields_kept()

	def assert_project_access(self, old_project: str | None) -> None:
		# The permission hook asks only for read access to the project.
		for project in (self.project, old_project):
			if project and not frappe.has_permission("Wikify Project", "write", doc=project):
				frappe.throw(
					_("You need write access to a project to add documents to it or to move them out of it."),
					frappe.PermissionError,
				)

	def assert_pipeline_fields_kept(self) -> None:
		before = self.get_doc_before_save() or frappe._dict(pdf=self.pdf, status="Processing")
		if any((self.get(field) or None) != (before.get(field) or None) for field in PIPELINE_FIELDS):
			frappe.throw(
				_("The PDF, status and wiki of a document cannot be changed here."), frappe.PermissionError
			)

	def after_insert(self) -> None:
		update_import_count(self.project)
		attach_to_import(self.name)

	def make_thumbnail(self) -> None:
		# An import without a thumbnail is fine; the list shows an icon.
		try:
			webp = render_thumbnail(find_import_file(self.name).get_full_path())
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
		if is_stopping(self):
			frappe.throw(
				_("Wikify is still finishing the pages it was reading. Delete the document in a moment."),
				title=_("Cannot delete"),
			)
		frappe.db.delete("Import Log Entry", {"import": self.name})
		frappe.db.delete("Import Run", {"import": self.name})
		if self.source_document:
			frappe.delete_doc("Source Document", self.source_document, ignore_permissions=True, force=True)
		update_import_count(self.project, excluding=self.name)


def on_doctype_update() -> None:
	frappe.db.add_unique("Wikify Import", ["owner", "request_key"])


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
		# The list shows only the top of a page, so the rest of a tall one is left out.
		clip = page.rect
		clip.y1 = min(clip.y1, clip.y0 + THUMBNAIL_MAX_HEIGHT / scale)
		pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
	image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
	buffer = io.BytesIO()
	image.save(buffer, "WEBP", quality=80)
	return buffer.getvalue()

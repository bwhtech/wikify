"""Which File an import reads, and which files may become an import."""

from __future__ import annotations

from typing import TYPE_CHECKING

import frappe
import pymupdf
from frappe import _
from frappe.utils import cint

from wikify.engine import pdf_utils, settings

if TYPE_CHECKING:
	from frappe.core.doctype.file.file import File

PDF_HEADER = b"%PDF-"
# PDF readers accept a file with some other bytes before the header.
HEADER_SEARCH_BYTES = 1024
# In square points, so also the pixels of the 72 dpi image that the page parser makes. A0 is 8 million.
MAX_PAGE_AREA = 50_000_000


class PdfRefusedError(frappe.ValidationError):
	pass


def assert_importable(file_url: str) -> File:
	"""The File behind this URL, if the current user may import it. Every new import passes here."""
	file = find_readable_file(file_url)
	if not file:
		frappe.throw(_("You are not allowed to import {0}.").format(file_url), frappe.PermissionError)
	if not file.is_private:
		frappe.throw(_("{0} is a public file. Upload it as a private file.").format(file.file_name))
	if not is_pdf(file):
		frappe.throw(_("{0} is not a PDF.").format(file.file_name))
	assert_within_limits(file)
	return file


def assert_within_limits(file: File) -> None:
	"""Refuse a PDF that Wikify cannot open or that is too large. The import job checks this too,
	because a document can be older than the limits or inserted without them."""
	try:
		with pymupdf.open(file.get_full_path()) as document:
			reason = find_refusal(document, file.file_name)
	except pymupdf.FileNotFoundError:
		raise
	except Exception:
		reason = _("{0} is damaged and cannot be opened.").format(file.file_name)
	if reason:
		frappe.throw(reason, PdfRefusedError)


def find_refusal(document: pymupdf.Document, file_name: str) -> str | None:
	if document.needs_pass:
		return _("{0} is protected with a password. Remove the password, then upload it again.").format(
			file_name
		)
	limit = cint(settings.get("max_pdf_pages")) or settings.DEFAULTS["max_pdf_pages"]
	if document.page_count > limit:
		return _("{0} has {1} pages. The limit is {2} pages per PDF. Split it into smaller PDFs.").format(
			file_name, document.page_count, limit
		)
	if not document.page_count:
		return _("{0} has no pages.").format(file_name)
	for number in range(document.page_count):
		if page_area(document, number) > MAX_PAGE_AREA:
			return _("Page {0} of {1} is too large. Save it with a smaller page size.").format(
				number + 1, file_name
			)
	return None


def page_area(document: pymupdf.Document, number: int) -> float:
	"""Without loading the page, because that reads all its resources and a PDF can list many."""
	kind, unit = document.xref_get_key(document.page_xref(number), "UserUnit")
	if kind == "xref":
		unit = document.xref_object(int(unit.split()[0]))
	scale = 1 if kind == "null" else float(unit)
	return pdf_utils.pixel_area(document.page_cropbox(number)) * scale**2


def attach_to_import(import_name: str) -> None:
	"""Tie the import to one File, so a later file at the same URL can never take its place."""
	file_url, owner = frappe.db.get_value("Wikify Import", import_name, ["pdf", "owner"])
	file = find_readable_file(file_url, owner)
	if not file:
		return
	if belongs_to_a_document(file) or file.owner != owner:
		file.create_attachment_copy("Wikify Import", import_name, "pdf", ignore_permissions=True)
		return
	file.db_set(
		{
			"attached_to_doctype": "Wikify Import",
			"attached_to_name": import_name,
			"attached_to_field": "pdf",
		}
	)


def belongs_to_a_document(file: File) -> bool:
	if file.attached_to_doctype != "Wikify Import":
		return bool(file.attached_to_name)
	# A Desk upload is attached to the temporary name of the unsaved form.
	return bool(frappe.db.exists("Wikify Import", file.attached_to_name))


def find_import_file(import_name: str) -> File | None:
	file_url = frappe.db.get_value("Wikify Import", import_name, "pdf")
	attached = files_at(file_url, attached_to_doctype="Wikify Import", attached_to_name=import_name)
	return frappe.get_doc("File", attached[0]) if attached else None


def find_readable_file(file_url: str, user: str | None = None) -> File | None:
	for name in files_at(file_url):
		if frappe.has_permission("File", "read", doc=name, user=user):
			return frappe.get_doc("File", name)
	return None


def files_at(file_url: str, **filters) -> list[str]:
	rows = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_folder": 0, **filters},
		fields=["name", "file_url"],
		order_by="creation desc",
	)
	# MariaDB ignores case and accents, so it also returns other files, maybe of other users.
	return [row.name for row in rows if row.file_url == file_url]


def is_pdf(file: File) -> bool:
	if not file.file_name.lower().endswith(".pdf"):
		return False
	try:
		with open(file.get_full_path(), "rb") as content:  # nosemgrep
			return PDF_HEADER in content.read(HEADER_SEARCH_BYTES)
	except OSError:
		return False

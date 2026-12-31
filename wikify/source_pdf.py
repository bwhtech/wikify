"""Which File an import reads, and which files may become an import."""

from __future__ import annotations

from typing import TYPE_CHECKING

import frappe
import pymupdf
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.utils import cint
from frappe.utils.pdf import pdf_contains_js

from wikify.engine import pdf_utils, settings

if TYPE_CHECKING:
	from frappe.core.doctype.file.file import File

PDF_HEADER = b"%PDF-"
# PDF readers accept a file with some other bytes before the header.
HEADER_SEARCH_BYTES = 1024
# In square points, so also the pixels of the 72 dpi image that the page parser makes. A0 is 8 million.
MAX_PAGE_AREA = 50_000_000
# Under the 140 characters of a Data field, because Frappe can add a few to make the name unique.
MAX_FILE_NAME = 130


class PdfRefusedError(frappe.ValidationError):
	pass


def save_upload(file_name: str, content: bytes) -> File:
	# Frappe refuses a file over the size limit itself, before it opens the PDF.
	is_small_enough = len(content) <= get_max_file_size()
	if is_small_enough and (reason := find_upload_refusal(file_name, content)):
		frappe.throw(reason, PdfRefusedError)
	if len(file_name) > MAX_FILE_NAME:
		file_name = file_name[: MAX_FILE_NAME - 4].strip() + file_name[-4:]
	return frappe.new_doc("File", file_name=file_name, content=content, folder="Home", is_private=1).insert()


def find_upload_refusal(file_name: str, content: bytes) -> str | None:
	if not file_name.lower().endswith(".pdf"):
		return _("The name of {0} must end in .pdf. Rename the file, then upload it again.").format(file_name)
	if PDF_HEADER not in content[:HEADER_SEARCH_BYTES]:
		return damaged_message(file_name)
	try:
		with pymupdf.open(stream=content, filetype="pdf") as document:
			if reason := find_refusal(document, file_name):
				return reason
		# Frappe checks this too when it saves the file, but there a damaged PDF is only a server error.
		if pdf_contains_js(content):
			return _("{0} contains scripts. Print it to a new PDF, then upload that.").format(file_name)
	except Exception as error:
		# pypdf 7 raises its own error in place of the RecursionError, and keeps that as the cause.
		if isinstance(error, RecursionError) or isinstance(error.__cause__, RecursionError):
			return _(
				"{0} has too many links to check it for scripts. Print it to a new PDF, then upload that."
			).format(file_name)
		return damaged_message(file_name)
	return None


def damaged_message(file_name: str) -> str:
	return _("{0} is damaged or is not a real PDF. Upload a new copy.").format(file_name)


def find_own_uploads(names: list[str]) -> list[File]:
	"""The Files among these that the current user uploaded and that no record uses."""
	unused = {"owner": frappe.session.user, "is_private": 1, "attached_to_name": ["is", "not set"]}
	found = frappe.get_all("File", filters={"name": ["in", names], **unused}, pluck="name")
	return [frappe.get_doc("File", name) for name in found]


def discard_uploads(names: list[str]) -> None:
	for upload in find_own_uploads(names):
		# An import that started a moment ago can have taken the file.
		file = frappe.get_doc("File", upload.name, for_update=True)
		if not file.attached_to_name and is_pdf(file):
			file.delete()


def count_pages(file: File) -> int:
	with pymupdf.open(file.get_full_path()) as document:
		return document.page_count


def find_copies(files: list[File], project: str) -> dict[str, dict]:
	"""By content hash, the newest import in this project that was made from the same PDF. Imports that
	the user cannot read are left out."""
	attached = frappe.get_all(
		"File",
		filters={
			"content_hash": ["in", [file.content_hash for file in files] or [""]],
			"attached_to_doctype": "Wikify Import",
		},
		fields=["content_hash", "attached_to_name"],
	)
	names = [row.attached_to_name for row in attached]
	imports = frappe.get_list(
		"Wikify Import",
		filters={"name": ["in", names or [""]], "project": project},
		fields=["name", "import_title"],
		order_by="creation asc",
		limit_page_length=0,
	)
	hashes = {row.attached_to_name: row.content_hash for row in attached}
	return {hashes[row.name]: {"name": row.name, "title": row.import_title} for row in imports}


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


def assert_within_limits(file: File, page_sizes: bool = False) -> None:
	"""Refuse a PDF that Wikify cannot open or that is too large. The import job checks this too,
	because a document can be older than the limits or inserted without them.

	Only the job asks for `page_sizes`. That loads every page, and a crafted PDF can make it slow."""
	try:
		with pymupdf.open(file.get_full_path()) as document:
			reason = find_refusal(document, file.file_name)
			if page_sizes and not reason:
				# Loading a page can make MuPDF repair the file, and then the page count can change.
				reason = find_large_page(document, file.file_name) or find_refusal(document, file.file_name)
	except pymupdf.FileNotFoundError:
		raise
	except Exception:
		reason = _("{0} is damaged and cannot be opened.").format(file.file_name)
	if reason:
		frappe.throw(reason, PdfRefusedError)


def find_refusal(document: pymupdf.Document, file_name: str) -> str | None:
	if document.needs_pass:
		return _("{0} has a password. Remove the password, then upload the file again.").format(file_name)
	limit = cint(settings.get("max_pdf_pages")) or settings.DEFAULTS["max_pdf_pages"]
	if document.page_count > limit:
		return _("{0} has {1} pages. The limit is {2} pages per PDF. Split it into smaller PDFs.").format(
			file_name, document.page_count, limit
		)
	if not document.page_count:
		return _("{0} has no pages.").format(file_name)
	return None


def find_large_page(document: pymupdf.Document, file_name: str) -> str | None:
	for page in document:
		if pdf_utils.pixel_area(page.rect) > MAX_PAGE_AREA:
			return _("Page {0} of {1} is too large. Save it with a smaller page size.").format(
				page.number + 1, file_name
			)
	return None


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

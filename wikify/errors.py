"""What a reader may see of an exception. Its raw text can hold a server path or the OpenRouter key."""

from __future__ import annotations

import frappe
import pymupdf
import requests
from frappe import _
from frappe.utils import get_bench_path, strip_html


class ReadableError(RuntimeError):
	"""An error whose text is written for readers, so it never holds a path or a secret."""


class AiStoppedError(frappe.ValidationError):
	"""No AI call can work now, so the work stops. What is finished is kept, and Retry goes on from there."""


class KeyRejectedError(AiStoppedError):
	pass


def reader_message(error: Exception) -> str:
	return known_message(error) or _("Unexpected error ({0}). Ask an admin for the details.").format(
		type(error).__name__
	)


def note_failure(error: Exception) -> str:
	"""The reader message of an error that stops here, so an unexpected one goes to the Error Log."""
	if not known_message(error):
		# Deferred, because the caller may roll back.
		frappe.log_error(title=f"Wikify: {type(error).__name__}", defer_insert=True)
	return reader_message(error)


def known_message(error: Exception) -> str | None:
	if isinstance(error, pymupdf.FileNotFoundError):
		return _("The PDF is missing on the server. Upload it again as a new document.")
	if isinstance(error, pymupdf.FileDataError):
		return _("The PDF could not be opened. It may be damaged.")
	if isinstance(error, requests.HTTPError):
		return str(error)
	if isinstance(error, requests.RequestException):
		return _("The AI model could not be reached ({0}).").format(type(error).__name__)
	if isinstance(error, (ReadableError, frappe.ValidationError)):
		text = strip_html(str(error))
		return None if get_bench_path() in text else text
	return None

from pathlib import Path

import frappe
from frappe.utils import get_files_path

from wikify.engine import pdf_utils


def execute() -> None:
	"""Store the image size of the pages parsed before Source Page had the fields."""
	pages = frappe.get_all(
		"Source Page", filters={"image": ["is", "set"], "image_width": 0}, fields=["name", "image"]
	)
	updates = {}
	for page in pages:
		width, height = read_size(page.image)
		if width and height:
			updates[page.name] = {"image_width": width, "image_height": height}
	frappe.db.bulk_update("Source Page", updates, update_modified=False)


def read_size(file_url: str) -> tuple[int, int]:
	path = Path(get_files_path(Path(file_url).name, is_private=file_url.startswith("/private/")))
	if not path.is_file():
		return 0, 0
	with path.open("rb") as image:
		return pdf_utils.png_size(image.read(pdf_utils.PNG_HEADER_BYTES))

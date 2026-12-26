from __future__ import annotations

import base64
import math
from pathlib import Path

import fitz

from wikify.engine import config, regions

# About 75 MB of memory. An A1 page at 150 dpi still fits without scaling down.
MAX_RENDER_PIXELS = 25_000_000


def png_to_data_url(png_bytes: bytes) -> str:
	b64 = base64.b64encode(png_bytes).decode("ascii")
	return f"data:image/png;base64,{b64}"


def classify_page(
	page,
	min_chars: int = config.VISUAL_MIN_CHARS,
	min_drawings: int = config.VISUAL_MIN_DRAWINGS,
) -> str:
	return regions.classify_page(page, min_chars, min_drawings)


def render_png(page, dpi: int = config.RENDER_DPI, clip=None) -> bytes:
	zoom = bounded_zoom(page.rect if clip is None else clip, dpi / 72.0)
	matrix = fitz.Matrix(zoom, zoom)
	return page.get_pixmap(matrix=matrix, clip=clip).tobytes("png")


def bounded_zoom(area, zoom: float) -> float:
	"""A lower zoom for an area whose image would go over the pixel ceiling."""
	return min(zoom, math.sqrt(MAX_RENDER_PIXELS / pixel_area(area)))


def pixel_area(area) -> float:
	"""Pixels of the area at 72 dpi. An image is never less than one pixel wide."""
	return max(area.width, 1) * max(area.height, 1)


def get_toc(pdf_path: str | Path) -> list[tuple[int, str, int]]:
	with fitz.open(pdf_path) as doc:
		return [(lvl, title, page) for lvl, title, page in doc.get_toc()]

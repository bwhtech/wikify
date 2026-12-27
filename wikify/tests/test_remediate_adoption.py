# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from __future__ import annotations

import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from wikify.engine import llm
from wikify.engine.remediate import (
	as_completed_within,
	content_chars,
	finish_images,
	pick_winner,
)
from wikify.engine.verify import PageScore


def candidate(method: str, markdown: str, composite: float, eligible: bool = True) -> tuple:
	score = PageScore(
		page_no=6,
		text_recall=0.0,
		extra_ratio=0.0,
		table_score=None,
		judge_score=None,
		composite=composite,
		verdict="review",
	)
	return (method, markdown, score, eligible)


GOOD_MARKDOWN = (
	"# Capital asset\n\nA capital asset means property of any kind held by an assessee, "
	"whether or not connected with his business or profession [Section 2(14)].\n"
)
OCR_NOISE = "# TIE TIT Molo"


class TestAdoptionFloors(unittest.TestCase):
	def test_near_empty_candidate_never_beats_one_with_content(self):
		candidates = [candidate("vlm", GOOD_MARKDOWN, 0.82), candidate("cleanup", OCR_NOISE, 0.058)]
		winner = pick_winner(candidates, baseline_composite=0.05, baseline_markdown="")
		self.assertEqual(winner[0], "vlm")

	def test_near_empty_candidate_is_not_adopted_even_when_it_is_the_only_one(self):
		candidates = [candidate("cleanup", OCR_NOISE, 0.058)]
		self.assertIsNone(pick_winner(candidates, baseline_composite=0.31, baseline_markdown=GOOD_MARKDOWN))

	def test_a_dramatically_worse_candidate_is_never_adopted(self):
		candidates = [candidate("vlm", GOOD_MARKDOWN, 0.91), candidate("cleanup", GOOD_MARKDOWN, 0.40)]
		winner = pick_winner(candidates, baseline_composite=0.30, baseline_markdown=GOOD_MARKDOWN)
		self.assertEqual(winner[0], "vlm")

	def test_a_candidate_below_the_baseline_it_came_from_is_never_adopted(self):
		candidates = [candidate("cleanup", GOOD_MARKDOWN, 0.40)]
		self.assertIsNone(pick_winner(candidates, baseline_composite=0.88, baseline_markdown=GOOD_MARKDOWN))

	def test_a_genuinely_blank_page_still_adopts_its_best_read(self):
		candidates = [candidate("cleanup", "# Notes", 0.62)]
		winner = pick_winner(candidates, baseline_composite=0.20, baseline_markdown="")
		self.assertEqual(winner[0], "cleanup")

	def test_ineligible_candidates_stay_ineligible(self):
		candidates = [candidate("vlm", GOOD_MARKDOWN, 0.95, eligible=False)]
		self.assertIsNone(pick_winner(candidates, baseline_composite=0.30, baseline_markdown=""))


class TestContentChars(unittest.TestCase):
	def test_ocr_noise_does_not_read_as_content(self):
		self.assertEqual(content_chars(OCR_NOISE), len("TIETITMolo"))

	def test_a_crop_on_its_own_does_not_read_as_content(self):
		self.assertEqual(content_chars("![Source page](/files/page-0006.png)"), 0)

	def test_a_diagram_reads_as_content(self):
		markdown = '```mermaid\nflowchart TD\n\tA["Capital asset"] --> B["Property of any kind"]\n```'
		self.assertGreater(content_chars(markdown), 40)


PAGE_SCAN = "/private/files/page-0001.png"


class TestFinishImages(unittest.TestCase):
	def test_a_made_up_logo_never_becomes_the_page_scan(self):
		cell = "<table><tr><td>{}</td><td>Travel policy</td></tr></table>\n\n" + GOOD_MARKDOWN
		row = "| {} | Travel policy |\n| --- | --- |\n| 1 | 2 |\n\n" + GOOD_MARKDOWN
		for page in (cell, row):
			for tag, kept in (
				("![Logo](logo.png)", ""),
				("![The logo](logo.png)", ""),
				('<img src="chart.png" alt="Sales > 5">', "Sales > 5"),
				("![Company logo](https://example.com/logo.png)", ""),
				("![Acorn logo](logo.png)", "Acorn"),
				('<img src="logo.png" alt="Acorn Travel">', "Acorn Travel"),
				("<img alt='' src='image1.png'/>", ""),
				("![Travel policy](image1.png)", ""),
				("![Yes](check.png)", "Yes"),
				("![✓](check.png)", "✓"),
				("![5](star.png)", "5"),
				("![Travel icon](plane.png)", "Travel icon"),
				("![Chart [2023]](chart.png)", "Chart [2023]"),
				(r"![Acorn \[TM\] logo](logo.png)", r"Acorn \[TM\]"),
				('![Acorn logo](logo(1).png "Acorn (UK)")', "Acorn"),
				("[![Logo](logo.png)](https://example.com)", ""),
				("[![Acorn logo](logo.png)](https://example.com)", "[Acorn](https://example.com)"),
				('<img src="logo.png" data-src="/files/logo.png" alt=Acorn>', "Acorn"),
			):
				with self.subTest(tag, page=page[:6]):
					self.assertEqual(finish_images(page.format(tag), PAGE_SCAN), page.format(kept).strip())

	def test_a_made_up_figure_leaves_its_caption_once(self):
		text = f"{GOOD_MARKDOWN}\n![Figure 5.1: New Message](image1.png)\n\nMore text."
		self.assertEqual(
			finish_images(text, PAGE_SCAN), f"{GOOD_MARKDOWN}\nFigure 5.1: New Message\n\nMore text."
		)
		captioned = f"{text}\n\nFigure 5.1: New Message"
		self.assertEqual(finish_images(captioned, PAGE_SCAN).count("Figure 5.1"), 1)

	def test_no_made_up_link_is_left_when_the_page_has_no_scan(self):
		self.assertEqual(finish_images("![Figure 1](image1.png)", ""), "")

	def test_links_to_stored_files_and_code_stay_as_they_are(self):
		for text in (
			"![Crop](/private/files/crop.png)",
			f'{GOOD_MARKDOWN}\n<table><tr><td><img src="/files/crop.png" alt="Logo"></td></tr></table>',
			f"{GOOD_MARKDOWN}\n<img src=/files/crop.png data-src=crop.png>",
			f'{GOOD_MARKDOWN}\n```html\n<img src="logo.png">\n\n\n![a](b.png)\n```\n',
			f'{GOOD_MARKDOWN}\nWrite `<img src="logo.png">` in the page.',
			GOOD_MARKDOWN,
		):
			with self.subTest(text):
				self.assertEqual(finish_images(text, PAGE_SCAN), text)

	def test_a_page_that_is_one_image_shows_its_scan(self):
		scan = f"![Source page]({PAGE_SCAN})"
		long_caption = "Certificate of incorporation with the seal of the registrar"
		for text, expected in (
			("", scan),
			(OCR_NOISE, f"{OCR_NOISE}\n\n{scan}"),
			("![Image](image1.png)", scan),
			(f"![{long_caption}](image1.png)", f"{long_caption}\n\n{scan}"),
		):
			with self.subTest(text):
				self.assertEqual(finish_images(text, PAGE_SCAN), expected)


class TestConcurrentReads(unittest.TestCase):
	def test_a_slow_page_does_not_hold_back_the_pages_read_after_it(self):
		started = []
		slow_page_may_finish = threading.Event()

		def read(page):
			if page == 1:
				slow_page_may_finish.wait(timeout=10)
			return page * 10

		with ThreadPoolExecutor(max_workers=3) as pool:

			def start(page):
				started.append(page)
				return page, pool.submit(read, page)

			results = []
			for page, value in as_completed_within((start(page) for page in range(1, 8)), depth=3):
				results.append((page, value))
				self.assertLessEqual(len(started) - len(results), 3)
				if len(results) == 6:
					slow_page_may_finish.set()

		self.assertEqual(results[-1], (1, 10))
		self.assertCountEqual(results, [(page, page * 10) for page in range(1, 8)])

	def test_metrics_are_kept_per_thread(self):
		llm.reset_metrics()
		llm.record_metrics("main", "m", 1, {})

		def other_thread():
			llm.reset_metrics()
			llm.record_metrics("pool", "m", 1, {})
			return llm.get_metrics()

		with ThreadPoolExecutor(max_workers=1) as pool:
			pool_metrics = pool.submit(other_thread).result()

		self.assertEqual([m["label"] for m in pool_metrics], ["pool"])
		self.assertEqual([m["label"] for m in llm.get_metrics()], ["main"])

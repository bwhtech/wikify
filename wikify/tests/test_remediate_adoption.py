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
	pick_winner,
	repair_broken_image_tags,
	with_page_crop,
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


class TestPageCropFallback(unittest.TestCase):
	def test_a_near_empty_page_keeps_its_crop(self):
		self.assertIn("![Source page](/files/p.png)", with_page_crop(OCR_NOISE, "/files/p.png"))

	def test_a_page_with_content_is_left_alone(self):
		self.assertEqual(with_page_crop(GOOD_MARKDOWN, "/files/p.png"), GOOD_MARKDOWN)

	def test_no_image_means_no_change(self):
		self.assertEqual(with_page_crop(OCR_NOISE, ""), OCR_NOISE)


class TestRepairBrokenImageTags(unittest.TestCase):
	def test_a_hallucinated_tag_is_pointed_at_the_page_photo(self):
		md = "Some text.\n\n![Figure 5.1: New Message](image1.png)\n\nMore text."
		fixed = repair_broken_image_tags(md, "/private/files/page-0001.png")
		self.assertIn("![Figure 5.1: New Message](/private/files/page-0001.png)", fixed)
		self.assertNotIn("image1.png", fixed)
		self.assertIn("Some text.", fixed)
		self.assertIn("More text.", fixed)

	def test_duplicate_captions_are_each_fixed_independently(self):
		md = "![Button](image2.png) and ![Button](image3.png)"
		fixed = repair_broken_image_tags(md, "/files/p.png")
		self.assertEqual(fixed, "![Button](/files/p.png) and ![Button](/files/p.png)")

	def test_a_tag_already_pointing_at_a_real_file_is_left_alone(self):
		md = "![Crop](/private/files/existing-crop.png)"
		self.assertEqual(repair_broken_image_tags(md, "/files/p.png"), md)

	def test_no_page_image_means_no_change(self):
		md = "![Figure 1](image1.png)"
		self.assertEqual(repair_broken_image_tags(md, ""), md)

	def test_no_tags_means_no_change(self):
		self.assertEqual(repair_broken_image_tags(GOOD_MARKDOWN, "/files/p.png"), GOOD_MARKDOWN)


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

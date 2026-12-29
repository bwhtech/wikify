# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
import tempfile
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.engine import parse_pdf, remediate_pdf, store
from wikify.engine.loader.cleanup import clean_pages, strip_outer_markdown_fence
from wikify.engine.loader.sectionizer import (
	MAX_TITLE_LENGTH,
	Section,
	running_header_titles,
	sectionize,
)
from wikify.rag.chunk import build_chunks
from wikify.tests import _cleanup
from wikify.tests.test_parse_pipeline import _make_sample_pdf
from wikify.tests.test_remediate_pipeline import _MERMAID, _fake_chat


class TestStripMarkdownFence(IntegrationTestCase):
	def test_strips_outer_markdown_fence(self):
		table = "| a | b |\n|---|---|\n| 1 | 2 |"
		self.assertEqual(strip_outer_markdown_fence(f"```markdown\n{table}\n```"), table)

	def test_drops_commentary_after_the_fence(self):
		table = "| a | b |\n|---|---|\n| 1 | 2 |"
		wrapped = f"```markdown\n{table}\n```\n\nThe table is part of the manual."
		self.assertEqual(strip_outer_markdown_fence(wrapped), table)

	def test_strips_untagged_and_md_fences(self):
		self.assertEqual(strip_outer_markdown_fence("```\n# Title\n```"), "# Title")
		self.assertEqual(strip_outer_markdown_fence("```md\n# Title\n```"), "# Title")

	def test_leaves_plain_markdown_untouched(self):
		md = "# Title\n\n| a | b |\n|---|---|"
		self.assertEqual(strip_outer_markdown_fence(md), md)

	def test_leaves_mermaid_block_untouched(self):
		page = '```mermaid\nflowchart TD\nA["x"] --> B["y"]\n```'
		self.assertEqual(strip_outer_markdown_fence(page), page)

	def test_does_not_strip_when_inner_fence_present(self):
		wrapped = "```markdown\n# Title\n```mermaid\nflowchart TD\n```\n```"
		self.assertEqual(strip_outer_markdown_fence(wrapped), wrapped)


class TestSectionizer(IntegrationTestCase):
	def test_numbered_headings_nest_by_their_number(self):
		pages = [
			(1, "## 1. Introduction\nbody\n## 1.1 Scope\nscope body"),
			(2, "## 2. Procedures\nproc body"),
		]
		secs = sectionize(pages)
		titles = [(s.title, s.level) for s in secs]
		self.assertEqual(titles, [("1. Introduction", 1), ("1.1 Scope", 2), ("2. Procedures", 1)])
		scope = secs[1]
		self.assertEqual(scope.hierarchy_path, ["1. Introduction", "1.1 Scope"])
		self.assertEqual(secs[2].page_start, 2)

	def test_out_of_sequence_numbered_heading_is_demoted(self):
		pages = [(1, "## 1. First\na\n## 2. Second\nb\n## 1. Eclampsia\nc")]
		secs = sectionize(pages)
		levels = {s.title: s.level for s in secs}
		self.assertEqual(levels["1. First"], 1)
		self.assertEqual(levels["2. Second"], 1)
		self.assertEqual(levels["1. Eclampsia"], 2)

	def test_repeated_numbered_running_header_is_merged(self):
		pages = [
			(1, "## 3. Surgery\nintro"),
			(2, "## 3. Surgery\nmore on page two"),
			(3, "## 3. Surgery\nstill more"),
		]
		secs = sectionize(pages)
		self.assertEqual(len(secs), 1)
		self.assertEqual(secs[0].page_start, 1)
		self.assertEqual(secs[0].page_end, 3)
		self.assertIn("more on page two", secs[0].markdown)

	def test_unnumbered_heading_stays_under_the_numbered_section(self):
		pages = [
			(1, "# 3. Job Descriptions\na\n## 3.6.1 Nursing Supervisor\nb\n# Research\nc"),
			(2, "## 3.6.2 Charge Nurse\nd\n# Monday\ne\n# Tuesday\nf\n# 4. Records\ng"),
		]
		secs = sectionize(pages)
		paths = {s.title: s.hierarchy_path for s in secs}
		self.assertEqual(paths["Research"], ["3. Job Descriptions", "3.6.1 Nursing Supervisor", "Research"])
		self.assertEqual(paths["3.6.2 Charge Nurse"], ["3. Job Descriptions", "3.6.2 Charge Nurse"])
		self.assertEqual(paths["Tuesday"], ["3. Job Descriptions", "3.6.2 Charge Nurse", "Tuesday"])
		self.assertEqual(paths["4. Records"], ["4. Records"])

	def test_mixed_case_list_item_does_not_take_a_capitalised_chapter_number(self):
		pages = [
			(1, "# 3 JOB DESCRIPTIONS\na\n## 3.6.8 CAPD Nurse\nb\n# 4 Extra procedures\nc\n# 5 Teaching\nd"),
			(2, "# 4 RECORDS MAINTAINED\ne\n# 5 PATIENT ACCESS\nf"),
		]
		secs = sectionize(pages)
		paths = {s.title: s.hierarchy_path for s in secs}
		self.assertEqual(paths["5 Teaching"], ["3 JOB DESCRIPTIONS", "3.6.8 CAPD Nurse", "5 Teaching"])
		self.assertEqual(paths["4 RECORDS MAINTAINED"], ["4 RECORDS MAINTAINED"])
		self.assertEqual(paths["5 PATIENT ACCESS"], ["5 PATIENT ACCESS"])

	def test_number_continuing_a_nested_list_stays_in_the_list(self):
		pages = [
			(1, "# 1 SCOPE\na\n# 2 PROTOCOLS\nb\n# 1 HYPOTENSION\nc\n# 2 CRAMPS\nd\n# 3 HYPERKALEMIA\ne"),
			(2, "# 3 MEDICATION\nf"),
		]
		secs = sectionize(pages)
		paths = {s.title: s.hierarchy_path for s in secs}
		self.assertEqual(paths["3 HYPERKALEMIA"], ["2 PROTOCOLS", "3 HYPERKALEMIA"])
		self.assertEqual(paths["3 MEDICATION"], ["3 MEDICATION"])

	def test_chapter_on_the_page_after_a_nested_list_is_not_demoted(self):
		pages = [
			(1, "# 1 SCOPE\na\n# 2 PROTOCOLS\nb\n# 1 HYPOTENSION\nc\n# 2 CRAMPS\nd"),
			(2, "# 3 MEDICATION\ne"),
		]
		paths = {s.title: s.hierarchy_path for s in sectionize(pages)}
		self.assertEqual(paths["3 MEDICATION"], ["3 MEDICATION"])

	def test_unnumbered_heading_before_any_number_keeps_its_level(self):
		secs = sectionize([(1, "# Revision History\na\n# 1. Profile\nb")])
		self.assertEqual([(s.title, s.level) for s in secs], [("Revision History", 1), ("1. Profile", 1)])

	def test_content_before_any_heading_becomes_preamble(self):
		secs = sectionize([(1, "just some text\nno headings here")])
		self.assertEqual(len(secs), 1)
		self.assertEqual(secs[0].title, "Preamble")
		self.assertEqual(secs[0].level, 1)

	def test_content_before_the_first_heading_is_kept(self):
		pages = [
			(
				1,
				"- ✓ Concessions of Rs 2,500 are discussed.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n## 5.7 Billing\nbill body",
			),
		]
		secs = sectionize(pages)
		self.assertEqual((secs[0].title, secs[0].hierarchy_path), ("Preamble", ["Preamble"]))
		self.assertIn("Concessions of Rs 2,500", secs[0].markdown)
		self.assertIn("| 1 | 2 |", secs[0].markdown)
		self.assertEqual(secs[1].hierarchy_path, ["5.7 Billing"])

	def test_running_sub_header_variants_fold_into_the_open_section(self):
		running = "## 5.8 Policies on patient care"
		pages = [
			(1, f"{running}\n### 5.8.1 Chaperone\na\n{running}\n### 5.8.2 Antibiotics\nb"),
			(2, f"{running}\n### 5.8.3 Pain\nc"),
			(3, f"{running}\n### 5.8.4 Sedation\nd\n## 5.8Policies on patient care\n### 5.8.5 Restraints\ne"),
		]
		secs = sectionize(clean_pages(pages))
		self.assertEqual([s.title for s in secs].count("5.8 Policies on patient care"), 1)
		self.assertEqual(secs[0].title, "5.8 Policies on patient care")
		self.assertTrue(all(s.hierarchy_path[0] == "5.8 Policies on patient care" for s in secs))

	def test_repeated_chapter_title_with_another_number_or_plural_is_not_a_new_section(self):
		protocols = [
			(1, "# 6.1 PROTOCOLS FOR MANAGEMENT\n## 6.1.1 IgA nephropathy\na"),
			(2, "# 6. PROTOCOLS FOR MANAGEMENT\n## 6.1.2 Lupus nephritis\n#### Hydroxychloroquine.\nb"),
		]
		paths = {s.title: s.hierarchy_path for s in sectionize(protocols)}
		self.assertNotIn("6. PROTOCOLS FOR MANAGEMENT", paths)
		self.assertEqual(
			paths["6.1.2 Lupus nephritis"], ["6.1 PROTOCOLS FOR MANAGEMENT", "6.1.2 Lupus nephritis"]
		)
		self.assertIn("Hydroxychloroquine", paths)

		jobs = [
			(1, "# 3. JOB DESCRIPTIONS\n## 3.1 Head\na"),
			(2, "## 3. JOB DESCRIPTION\n## 3.2 Unit head\nb"),
		]
		paths = {s.title: s.hierarchy_path for s in sectionize(jobs)}
		self.assertNotIn("3. JOB DESCRIPTION", paths)
		self.assertEqual(paths["3.2 Unit head"], ["3. JOB DESCRIPTIONS", "3.2 Unit head"])

	def test_bold_line_continuing_the_numbering_is_a_heading(self):
		markdown = (
			"## 5.8.6 Blood Donation\na\n### 5.8.6.2 Donor criteria\nb\n"
			"**5.8.6.3 Requesting blood from blood bank**\n**For use in ward**\nc\n"
			"**5.8.6.4 For use in OR**\nd\n**1. Not a heading**\ne"
		)
		pages = [(1, markdown)]
		secs = sectionize(pages)
		self.assertEqual(
			[(s.title, s.level) for s in secs],
			[
				("5.8.6 Blood Donation", 3),
				("5.8.6.2 Donor criteria", 4),
				("5.8.6.3 Requesting blood from blood bank", 4),
				("5.8.6.4 For use in OR", 4),
			],
		)
		self.assertNotIn("Requesting blood", secs[1].markdown)
		self.assertIn("**For use in ward**", secs[2].markdown)
		self.assertIn("**1. Not a heading**", secs[3].markdown)

	def test_unnumbered_heading_never_parents_a_numbered_heading(self):
		pages = [(1, "# Contraindications\na\n# 5.8.4.2 Patient Assessment\nb\n### 5.8.5 Restraints\nc")]
		paths = {s.title: s.hierarchy_path for s in sectionize(pages)}
		self.assertEqual(paths["5.8.4.2 Patient Assessment"], ["5.8.4.2 Patient Assessment"])
		self.assertEqual(paths["5.8.5 Restraints"], ["5.8.5 Restraints"])

	def test_numbered_list_headings_nest_under_a_deep_numbered_section(self):
		pages = [
			(1, "#### 5.9.2.2 Staff tested for HIV\na\n# 1. Drug Regimen\nb\n# 2. Testing for HBsAg\nc"),
			(2, "# 6.1 PROTOCOLS\n## 6.1.1 IgA nephropathy\nd"),
		]
		paths = {s.title: s.hierarchy_path for s in sectionize(pages)}
		self.assertEqual(paths["1. Drug Regimen"], ["5.9.2.2 Staff tested for HIV", "1. Drug Regimen"])
		self.assertEqual(
			paths["2. Testing for HBsAg"], ["5.9.2.2 Staff tested for HIV", "2. Testing for HBsAg"]
		)
		self.assertEqual(paths["6.1.1 IgA nephropathy"], ["6.1 PROTOCOLS", "6.1.1 IgA nephropathy"])

	def test_emphasis_is_stripped_from_heading_titles(self):
		pages = [
			(1, "## _**Verbal Orders**_\nbody"),
			(2, "## **2. Procedures**\np\n## **2.1 Scope**\nq"),
		]
		secs = sectionize(pages)
		by_title = {s.title: s.level for s in secs}
		self.assertIn("Verbal Orders", by_title)
		self.assertEqual(by_title["2. Procedures"], 1)
		self.assertEqual(by_title["2.1 Scope"], 2)
		self.assertFalse(any("*" in s.title or s.title.startswith("_") for s in secs))

	def test_clean_pages_strips_varying_boilerplate_before_sectionizing(self):
		pages = [(1, "## 1. Intro\nbody\nPg 1 of 2"), (2, "## 2. Next\nbody\nPg 2 of 2")]
		secs = sectionize(clean_pages(pages))
		self.assertTrue(all("Pg" not in s.markdown for s in secs))
		self.assertEqual([s.title for s in secs], ["1. Intro", "2. Next"])

	def test_clean_pages_strips_a_header_style_that_covers_only_part_of_a_long_document(self):
		pages = [
			(number, f"{'NEPHROLOGY MANUAL' if number % 4 == 0 else 'PROCEDURE MANUAL'}\n\nbody {number}")
			for number in range(1, 101)
		]
		self.assertTrue(all("MANUAL" not in markdown for _, markdown in clean_pages(pages)))

	def test_pages_that_are_all_the_same_keep_their_text(self):
		fields = [f"Field {letter}: ________" for letter in "ABCDEFGHIJKL"]
		form = "\n\n".join(["# Leave request", *fields])
		layouts = {
			"page number": f"{form}\n\nPage {{number}} of 4",
			"page number above the company": f"{form}\n\n{{number}}\n\nwww.example.com",
			"page number below the company": f"ACME\n\nPage {{number}}\n\n{form}",
			"date": f"Date: {{number}} Jan 2026\n\n{form}",
			"header table": f"|ACME|Date: {{number}} Jan 2026|Page {{number}}|\n|---|---|---|\n\n{form}",
			"date without a label": f"|ACME|{{number}} Jan 2026|Page {{number}} of 4|\n|---|---|---|\n\n{form}",
			"lines in a cell": f"|ACME|QF-12<br>Date: {{number}} Jan 2026|\n|---|---|\n\n{form}",
			"sign-off row": f"{form}\n\n|Prepared by - {{number}}|Approved by - B|",
			"sign-off paragraphs": f"{form}\n\nPrepared by: {{number}}\n\nApproved by: B",
		}
		for name, layout in layouts.items():
			with self.subTest(name):
				pages = [(number, layout.format(number=number)) for number in range(1, 5)]
				logo = "![Logo](/private/files/logo.png)\n\n<!-- cover -->"
				cleaned = clean_pages([(1, f"{logo}\n\n{pages[0][1]}"), *pages[1:], (5, "")])
				for _, markdown in cleaned[:4]:
					self.assertEqual([field for field in fields if field not in markdown], [])

	def test_a_form_that_fills_a_part_of_a_document_keeps_its_text(self):
		form = "\n\n".join(f"Field {letter}: ________" for letter in "ABCDEFGHIJKL")
		topics = [(number, f"MANUAL\n\nWords about topic {number}") for number in range(1, 5)]
		cleaned = clean_pages([*topics, *((number, f"MANUAL\n\n{form}") for number in range(5, 9))])
		self.assertEqual({markdown for _, markdown in cleaned[4:]}, {form})

	def test_front_and_back_pages_that_repeat_keep_their_text(self):
		front = "Name: ____\n\n---\n\n________\n\n........\n\n<br>\n\nDate of birth"
		pages = [(number, front if number % 2 else "Sign here") for number in range(1, 7)]
		self.assertEqual(clean_pages(pages), pages)

	def test_pages_that_differ_only_between_angle_brackets_lose_their_running_header(self):
		pages = [(number, f"CLINICAL MANUAL\n\nGive if < {number} mg or > 10 mg") for number in range(1, 5)]
		self.assertTrue(all("MANUAL" not in markdown for _, markdown in clean_pages(pages)))

	def test_clean_pages_strips_signoff_footer_block(self):
		footer = "|**Prepared by - Dr. A**|**Issued by: QMC**|**Approved by - Dr. B**|\n|---|---|---|"
		pages = [(1, f"## 1. Intro\nreal body\n{footer}"), (2, f"## 2. Next\nmore body\n{footer}")]
		cleaned = dict(clean_pages(pages))
		for md in cleaned.values():
			self.assertNotIn("Prepared by", md)
			self.assertNotIn("Issued by", md)
			self.assertNotIn("|---|---|---|", md)
		self.assertIn("real body", cleaned[1])
		self.assertIn("more body", cleaned[2])

	def test_clean_pages_strips_page_numbers_and_headless_separator_rows(self):
		header = "NEPHROLOGY MANUAL\n\n| MAN/RPT/NEPH/001 | Ver.: 1 | Pg. {page} of 398 |\n|---|---|---|"
		table = "| Health worker | Action |\n|---|---|\n| Antibody 100 | Reassure |"
		pages = [
			(1, header.format(page=121) + f"\n\n## 5.7 Billing\n\n- Pay 2500 by noon.\n\n{table}\n\n121"),
			(2, header.format(page=122) + "\n\n- Second page item.\n\n122"),
			(3, header.format(page=123) + "\n\n- Third page item.\n\n123"),
		]
		cleaned = dict(clean_pages(pages))
		self.assertFalse(cleaned[1].startswith("|"))
		self.assertEqual(cleaned[2].strip(), "- Second page item.")
		self.assertNotIn("121", cleaned[1])
		self.assertIn(f"- Pay 2500 by noon.\n\n{table}", cleaned[1])

	def test_clean_pages_rejoins_a_sentence_split_by_a_page_break(self):
		pages = [
			(1, "- Organs are retrieved after withdrawal of life-sustaining\n\n132"),
			(
				2,
				"measures; the kidneys may be recovered.\n\n## 5.8.12 Grievances\n\n- Last item ends.\n\n133",
			),
			(3, "- New item starts the page.\n\n134"),
		]
		cleaned = dict(clean_pages(pages))
		self.assertEqual(
			cleaned[1],
			"- Organs are retrieved after withdrawal of life-sustaining measures; the kidneys may be recovered.",
		)
		self.assertNotIn("measures", cleaned[2])
		self.assertIn("## 5.8.12 Grievances", cleaned[2])
		self.assertEqual(cleaned[3], "- New item starts the page.")

	def test_title_is_clipped_to_the_storable_length(self):
		long_title = "DETERMINATION OF RESIDENTIAL STATUS OF " + "HINDU UNDIVIDED FAMILY " * 8
		secs = sectionize([(1, f"## {long_title}\nbody")])
		self.assertLessEqual(len(secs[0].title), MAX_TITLE_LENGTH)
		self.assertTrue(secs[0].title.endswith("…"))
		self.assertTrue(secs[0].title.startswith("DETERMINATION OF RESIDENTIAL STATUS"))
		self.assertNotIn(" …", secs[0].title)

	def test_clipped_title_fits_the_data_column(self):
		self.assertEqual(MAX_TITLE_LENGTH, frappe.db.VARCHAR_LEN)

	def test_long_titled_sections_all_reach_the_database(self):
		pages = [
			(1, "## Chapter One\nfirst"),
			(2, f"## {'X' * 200}\nsecond"),
			(3, "## Chapter Three\nthird"),
		]
		secs = sectionize(pages)
		self.assertEqual(len(secs), 3)
		self.assertEqual(secs[-1].title, "Chapter Three")
		self.assertEqual(max(s.page_end for s in secs), 3)

	def test_running_page_header_opens_one_section_not_one_per_page(self):
		pages = [
			(1, "# TRANSFER PRICING\n## Arm's Length Price\nalp body"),
			(2, "# TRANSFER PRICING\nmore alp body"),
			(3, "# TRANSFER PRICING\nstill more alp body"),
		]
		secs = sectionize(pages)
		self.assertEqual([s.title for s in secs], ["TRANSFER PRICING", "Arm's Length Price"])
		alp = secs[1]
		self.assertEqual(alp.page_end, 3)
		self.assertIn("still more alp body", alp.markdown)
		self.assertNotIn("TRANSFER PRICING", alp.markdown)

	def test_heading_repeated_mid_page_is_not_a_running_header(self):
		pages = [
			(page, f"## Chapter {page}\nlead in\nfiller\nfiller\n## Notes\nnote body") for page in (1, 2, 3)
		]
		self.assertNotIn("Notes", running_header_titles(pages))
		self.assertEqual(len([s for s in sectionize(pages) if s.title == "Notes"]), 3)

	def test_heading_on_two_pages_is_not_a_running_header(self):
		pages = [(1, "# Intro\na"), (2, "# Intro\nb")]
		self.assertEqual(running_header_titles(pages), set())

	def test_clean_pages_keeps_data_row_mentioning_approved_by_once(self):
		table = "| Step | Status |\n|---|---|\n| Reviewed and approved by committee | done |"
		pages = [(1, f"## 1. Audit\n{table}")]
		cleaned = dict(clean_pages(pages))
		self.assertIn("approved by committee", cleaned[1])
		self.assertIn("|---|---|", cleaned[1])

	def test_clean_pages_keeps_a_section_heading_repeated_under_the_running_header(self):
		pages = [
			(number, f"QMS MANUAL\n\n{'## Purpose' if number % 7 == 1 else ''}\n\nbody {number}")
			for number in range(1, 101)
		]
		cleaned = clean_pages(pages)
		self.assertTrue(all("QMS MANUAL" not in markdown for _, markdown in cleaned))
		self.assertEqual(sum(markdown.count("## Purpose") for _, markdown in cleaned), 15)

	def test_clean_pages_joins_a_table_that_runs_over_three_pages(self):
		header = "| Drug | Dose |\n|---|---|"
		pages = [
			(1, f"Intro\n\n{header}\n| Amikacin | 1 |\n| Gentamicin | 2 |"),
			(2, f"{header}\n| Cefazolin | 3 |\n| Vancomycin | 4 |"),
			(3, f"{header}\n| Meropenem | 5 |\n\nAfter the table."),
		]
		joined = "\n\n".join(markdown for _, markdown in clean_pages(pages))
		self.assertEqual(joined.count("| Drug | Dose |"), 1)
		self.assertLess(joined.index("Vancomycin"), joined.index("Meropenem"))
		self.assertIn("After the table.", joined)

	def test_a_section_spans_the_pages_its_stitched_table_came_from(self):
		header = "| Drug | Dose |\n|---|---|"
		pages = [
			(1, f"## 2. Dose table\n\n{header}\n| Amikacin | 1 |"),
			(2, f"{header}\n| Cefazolin | 3 |"),
			(3, f"{header}\n| Meropenem | 5 |"),
			(4, "## 3. After the table\n\nClosing text."),
		]
		secs = sectionize(clean_pages(pages))
		self.assertEqual([(s.page_start, s.page_end) for s in secs], [(1, 3), (4, 4)])

	def test_clean_pages_keeps_lettered_sub_steps_as_rows(self):
		table = (
			"| Step | Action |\n|---|---|\n| 1 | Prepare the tray |\n| a | gather gloves |\n"
			"| b | gather swabs |\n| 2 | Clean the site |\n| 3 | Insert the line |"
		)
		self.assertIn("| a | gather gloves |", clean_pages([(1, table)])[0][1])

	def test_a_numbered_data_table_is_not_a_contents_page(self):
		rows = "\n".join(f"| {n} | Item {n} | {n * 10} |" for n in range(1, 7))
		page = f"## 5 Supplies\n\nIntro.\n\n## 5.3 Equipment list\n\n| S.No | Item | Qty |\n|---|---|---|\n{rows}"
		secs = sectionize([(1, page)])
		self.assertEqual([s.title for s in secs], ["5 Supplies", "5.3 Equipment list"])

	def test_table_of_contents_is_one_section_that_never_opens_chapters(self):
		table_rows = "\n".join(f"| 1.{n} | Scope of service {n} | {18 + n} |" for n in range(1, 7))
		procedure_rows = "\n".join(f"| 5.{n} | Policies for topic {n} | {95 + n} |" for n in range(1, 7))
		list_rows = "\n".join(f"  - 6.1.{n} Protocol {n} — {200 + n}" for n in range(1, 7))
		pages = [
			(1, "# PROCEDURE MANUAL\n\n## REVISION HISTORY\nrevisions"),
			(2, f"## Contents\n\n| S.No | CONTENTS | Pg No |\n|---|---|---|\n{table_rows}"),
			(
				3,
				f"## 5 Procedures for access of the patients\n\n| No. | Topic | Page |\n|---|---|---|\n{procedure_rows}",
			),
			(4, f"- 6.1 Protocols — 199\n{list_rows}\n\n**4**"),
			(5, "# 1. PROFILE OF THE DEPARTMENT\n\n## Overview\nIn the year 1900 the institution began."),
		]
		secs = sectionize(pages)
		self.assertEqual(
			[(s.title, s.level) for s in secs],
			[
				("PROCEDURE MANUAL", 1),
				("REVISION HISTORY", 2),
				("Contents", 1),
				("1. PROFILE OF THE DEPARTMENT", 1),
				("Overview", 2),
			],
		)
		contents = secs[2]
		self.assertEqual((contents.page_start, contents.page_end), (2, 4))
		self.assertIn("5 Procedures for access of the patients", contents.markdown)
		self.assertIn("6.1.6 Protocol 6 — 206", contents.markdown)

	def test_link_markup_is_stripped_from_heading_titles(self):
		secs = sectionize([(1, "# [PROCEDURE MANUAL - NEPHROLOGY](#)\n\n## REVISION HISTORY\nrows")])
		self.assertEqual(secs[0].title, "PROCEDURE MANUAL - NEPHROLOGY")

	def test_lowercase_or_colon_heading_is_a_bold_label(self):
		markdown = (
			"# **IMMEDIATE PRE-OPERATIVE PROTOCOLS**\nintro\n# **are carried out as below:**\n"
			"- PreHD: WBC\n# **Drug list:**\n- MMF 8 am\n# 5.1 Definitions:\nterms"
		)
		pages = [(1, markdown)]
		secs = sectionize(pages)
		self.assertEqual([s.title for s in secs], ["IMMEDIATE PRE-OPERATIVE PROTOCOLS", "5.1 Definitions:"])
		self.assertIn("**are carried out as below:**\n- PreHD: WBC\n**Drug list:**", secs[0].markdown)

	def test_clean_pages_strips_the_rest_of_a_signoff_footer_table(self):
		html = (
			"<table><tr><td>**Prepared by: Dr. A & Dr. B**</td><td>**Issued by: QMC**</td>"
			"<td>**Approved by: Dr. C**</td></tr></table>"
		)
		wrapped = "|**Prepared by: Dr. A**|**Issued by: QMC**|**Approved by: Dr. C**|\n|---|---|---|\n|**& Dr. B**|||"
		cleaned = dict(clean_pages([(1, f"real body\n\n{html}"), (2, f"more body\n\n{wrapped}")]))
		self.assertEqual(cleaned, {1: "real body", 2: "more body"})

	def test_clean_pages_strips_signoff_footer_written_as_text(self):
		pipes = "Prepared by: Dr. A, Dr. B | Issued by: QMC | Approved by: Dr. C"
		merged = "**Prepared by: Dr. A, Dr. Issued by: QMC Approved by: Dr. C B** "
		paragraphs = "Prepared by: Dr. A, Dr. B\n\nIssued by: QMC\n\nApproved by: Dr. C"
		pages = [
			(1, f"## DONOR WITH OBESITY\nreal body\n\n{pipes}"),
			(2, f"- more body\n\n{merged}\n"),
			(3, f"## DIABETIC PATIENT\n\n{paragraphs}\n\nThe protocol is approved by the HOD."),
		]
		cleaned = dict(clean_pages(pages))
		for md in cleaned.values():
			self.assertNotIn("Prepared by", md)
			self.assertNotIn("Issued by", md)
		self.assertIn("real body", cleaned[1])
		self.assertIn("- more body", cleaned[2])
		self.assertIn("approved by the HOD", cleaned[3])

	def test_clean_pages_keeps_html_tables_that_recur_on_every_page(self):
		header = "PROCEDURE MANUAL - NEPHROLOGY\n\nMAN/RPT/NEPH/001 | Ver.: 1 | Pg. {page} of 398\n\n"
		table = (
			"<table>\n<tr>\n<th>Nursing Action</th>\n<th>Rationale</th>\n</tr>\n"
			"<tr>\n<td>1. Check doctor's order.</td>\n<td>Gains cooperation</td>\n</tr>\n"
			"<tr><td>2. Administer inj. calcium gluconate.</td><td>Prevents hypocalcemia\n"
			"<tr><td>3. Remove sutures.</td><td>Avoids blood loss</td></tr>\n</table>"
		)
		pages = [
			(page, header.format(page=page) + f"## Step {page}\n\n{table}\n\nNotes {page}.")
			for page in (1, 2, 3)
		]
		cleaned = dict(clean_pages(pages))
		self.assertIn(
			"| Nursing Action | Rationale |\n|---|---|\n"
			"| 1. Check doctor's order. | Gains cooperation |\n"
			"| 2. Administer inj. calcium gluconate. | Prevents hypocalcemia |\n"
			"| 3. Remove sutures. | Avoids blood loss |",
			cleaned[2],
		)

	def test_clean_pages_stitches_a_table_row_split_by_a_page_break(self):
		header = "PROCEDURE MANUAL - NEPHROLOGY\n\nMAN/RPT/NEPH/001 | Ver.: 1 | Pg. {page} of 398\n\n"
		first = (
			"|**Nursing Action**|**Rationale**|\n|---|---|\n"
			"|1. Inspect the previous dressing|Confirms the need.|\n"
			"|2. Explain the procedure and<br>position him according to the|Helps gain co-operation.|\n"
			"|**MAN/RPT/NEPH/001 Ver.:**|**1 Issue :1**<br>Pg.**2 of 398**|\n"
			"|convenience to access the site.||\n"
			"|3. Send blood for investigations|Electrolytes are removed during the process of|"
		)
		second = (
			"<table>\n<tr>\n<td>(Ca, PO4, Na, K)</td>\n<td>plasmapheresis.</td>\n</tr>\n"
			"<tr>\n<td>4. Check BP.</td>\n<td>Identifies complications.</td>\n</tr>\n</table>\n\n"
			"# **Specific Instructions:**\n\n- Avoid swimming."
		)
		pages = [
			(1, header.format(page=1) + first),
			(2, header.format(page=2) + second),
			(3, header.format(page=3)),
		]
		secs = sectionize(clean_pages(pages))
		self.assertEqual(
			secs[0].markdown,
			"|**Nursing Action**|**Rationale**|\n|---|---|\n"
			"|1. Inspect the previous dressing|Confirms the need.|\n"
			"| 2. Explain the procedure and<br>position him according to the convenience to access the site. "
			"| Helps gain co-operation. |\n"
			"| 3. Send blood for investigations (Ca, PO4, Na, K) "
			"| Electrolytes are removed during the process of plasmapheresis. |\n"
			"| 4. Check BP. | Identifies complications. |\n\n"
			"**Specific Instructions:**\n\n- Avoid swimming.",
		)

	def test_clean_pages_strips_running_headers_wrapped_in_markup(self):
		pages = [
			(
				1,
				"PROCEDURE MANUAL\n\n> **MAN/RPT/NEPH/001 Ver.: 1**\n\n> **Date:10/11/2023** Pg. **321 of 398**\n\n- First.",
			),
			(
				2,
				"||PROCEDURE MANUAL||\n|---|---|---|\n|**MAN/RPT/NEPH/001**|<br>**Ver.: 1**|Pg.**322 of 398**|\n\n- Second.",
			),
			(
				3,
				"PROCEDURE MANUAL\n\n**MAN/RPT/NEPH/001 Ver.: 1 Date:10/11/2023** Pg. **323 of 398**\n\n- Third.",
			),
			(
				4,
				"PROCEDURE MANUAL **MAN/RPT/NEPH/001 Ver.: 1 Date:10/11/2023** Pg. **324 of 398**\n\n- Fourth.\n\n**324**",
			),
		]
		cleaned = dict(clean_pages(pages))
		self.assertEqual(cleaned, {1: "- First.", 2: "- Second.", 3: "- Third.", 4: "- Fourth."})

	def test_clean_pages_keeps_a_label_that_recurs_mid_page(self):
		header = "PROCEDURE MANUAL\n\nMAN/RPT/NEPH/001 | Ver.: 1 | Pg. {page} of 398\n\n"
		body = "## 6.4.{page} Step {page}\n\n**Definition**\n\nText {page}.\n\n## Procedure\n\n1. Do {page}.\n\nFooter note"
		pages = [(page, header.format(page=page) + body.format(page=page)) for page in range(1, 6)]
		cleaned = dict(clean_pages(pages))
		for page in range(1, 6):
			self.assertEqual(
				cleaned[page],
				f"## 6.4.{page} Step {page}\n\n**Definition**\n\nText {page}.\n\n## Procedure\n\n1. Do {page}.",
			)

	def test_stray_bold_markers_are_stripped_from_titles(self):
		secs = sectionize([(1, "# 3. **Other equipment:\n- Gloves\n# **CRRT Order sheet** :\n- Form")])
		self.assertEqual([s.title for s in secs], ["3. Other equipment:"])
		self.assertIn("**CRRT Order sheet :**", secs[0].markdown)

	def test_numbered_list_items_inside_a_sub_section_stay_under_it(self):
		extra_duties = (
			"# 4. Extra procedures to be performed by the CAPD nurse educator:\n\n- Assist PET\n\n"
			"# 5. Other responsibilities of the CAPD Nurse educator\n\n- Attend meetings"
		)
		administration = (
			"## 11. Administration\n\n- Plan duty rosters\n\n"
			"## 3.6.9 RENAL TRANSPLANT CO-ORDINATOR\n\n**Qualification:** nurse"
		)
		pages = [
			(5, "## 3.6.8 CAPD Nurse Educator\n\nThe CAPD nurse educator trains patients."),
			(
				7,
				"# 3. Responsibilities of the CAPD Nurse Educator towards inpatients\n\n- Check the log-book",
			),
			(8, extra_duties),
			(9, administration),
			(13, "## 3.7 Allied Health Staff\n\n### 3.7.1 Pharmacist\n\n- Dispensing"),
			(14, "# 4. PROTOCOLS\n\n## 4.1 Dialysis\n\n- Prime the circuit"),
		]
		self.assertEqual(
			[section.hierarchy_path for section in sectionize(pages)],
			[
				["3.6.8 CAPD Nurse Educator"],
				[
					"3.6.8 CAPD Nurse Educator",
					"3. Responsibilities of the CAPD Nurse Educator towards inpatients",
				],
				[
					"3.6.8 CAPD Nurse Educator",
					"4. Extra procedures to be performed by the CAPD nurse educator:",
				],
				["3.6.8 CAPD Nurse Educator", "5. Other responsibilities of the CAPD Nurse educator"],
				["3.6.8 CAPD Nurse Educator", "11. Administration"],
				["3.6.9 RENAL TRANSPLANT CO-ORDINATOR"],
				["3.7 Allied Health Staff"],
				["3.7 Allied Health Staff", "3.7.1 Pharmacist"],
				["4. PROTOCOLS"],
				["4. PROTOCOLS", "4.1 Dialysis"],
			],
		)

	def test_a_parent_heading_met_after_its_sub_sections_becomes_their_group(self):
		policies = "6.2.1 POLICIES FOR MANAGEMENT OF HEMODIALYSIS"
		first_page = (
			"Saline dialysis is reserved for bleeding patients.\n\n"
			"## 6.2.1.3ASSESSMENT AND MONITORING\n\nPatients develop complications."
		)
		pages = [
			(1, first_page),
			(3, "## 6.2.1.4 PROTOCOL FOR VASCULAR ACCESS\n\n### AV FISTULA\n\nCannulate with care."),
			(19, f"# {policies}\n\n## 6.2.1.8 Emergency Dialysis\n\nDialyse within an hour."),
			(20, f"## {policies}\n\n### 6.2.1.9 Temporary Vascular Access\n\nUse a femoral catheter."),
		]
		sections = sectionize(pages)
		self.assertEqual(
			[section.hierarchy_path for section in sections],
			[
				["Preamble"],
				[policies],
				[policies, "6.2.1.3 ASSESSMENT AND MONITORING"],
				[policies, "6.2.1.4 PROTOCOL FOR VASCULAR ACCESS"],
				[policies, "6.2.1.4 PROTOCOL FOR VASCULAR ACCESS", "AV FISTULA"],
				[policies, "6.2.1.8 Emergency Dialysis"],
				[policies, "6.2.1.9 Temporary Vascular Access"],
			],
		)
		self.assertEqual((sections[1].level, sections[1].markdown, sections[1].page_start), (3, "", 1))
		self.assertEqual(sections[4].markdown, "Cannulate with care.")

	def test_running_chapter_header_at_a_page_top_is_dropped(self):
		pages = [
			(10, "## 3.6.9 RENAL TRANSPLANT CO-ORDINATOR\n\n- Maintain the registry."),
			(
				13,
				"# 3. JOB DESCRIPTIONS\n\n## 3.7 Allied Health Staff\n\n### 3.7.1 Pharmacist\n\n- Dispensing",
			),
			(14, "### 3.7.2 Transplant Coordinator\n\n- Counsel donors."),
			(15, "# 3. JOB DESCRIPTION\n\n## 3.7.3 Dialysis therapists\n\n- Prime the circuit."),
		]
		sections = sectionize(pages)
		self.assertEqual(
			[section.title for section in sections],
			[
				"3.6.9 RENAL TRANSPLANT CO-ORDINATOR",
				"3.7 Allied Health Staff",
				"3.7.1 Pharmacist",
				"3.7.2 Transplant Coordinator",
				"3.7.3 Dialysis therapists",
			],
		)
		self.assertFalse(any("JOB DESCRIPTION" in section.markdown for section in sections))

	def test_a_numbered_section_never_nests_under_another_chapter(self):
		markdown = (
			"# 3. **Other equipment:** \n\n- Gloves\n\n## Patient Preparation\n\nExplain the procedure.\n\n"
			"# **6.4.2. CENTRAL VENOUS CATHETERIZATION** \n\n# **Definition** \n\nA double lumen catheter."
		)
		pages = [(1, markdown)]
		self.assertEqual(
			[section.hierarchy_path for section in sectionize(pages)],
			[
				["3. Other equipment:"],
				["3. Other equipment:", "Patient Preparation"],
				["6.4.2. CENTRAL VENOUS CATHETERIZATION"],
				["6.4.2. CENTRAL VENOUS CATHETERIZATION", "Definition"],
			],
		)

	def test_clean_pages_keeps_a_list_continued_on_the_next_page_in_its_place(self):
		hyperkalemia = (
			"## 7. HYPERKALEMIA\n\n4. **Drugs:** given on verbal order\n"
			"   - Administer Inj. Dextrose 50% with Inj. Actrapid.\n"
			"   - Administer Salbutamol nebulization 5mg.\n\n169"
		)
		pages = [
			(169, hyperkalemia),
			(
				170,
				"- Keep Inj.Calcium Gluconate 10% ready.\n\n## CENTRAL VENOUS CATHETER BLOCK\n\n- Flush it.\n\n170",
			),
			(
				323,
				"# **2.  Patient/family**\n\n- 1) Explain the cost to the patient\n\n- 2) Obtain consent\n\n323",
			),
			(
				324,
				"3) Instruct patient not to touch the sterile area\n4) Explain it is a temporary access\n\n## Procedure",
			),
		]
		cleaned = dict(clean_pages(pages))
		self.assertEqual(
			cleaned[170],
			"   - Keep Inj.Calcium Gluconate 10% ready.\n\n## CENTRAL VENOUS CATHETER BLOCK\n\n- Flush it.",
		)
		self.assertEqual(
			cleaned[324],
			"- 3) Instruct patient not to touch the sterile area\n- 4) Explain it is a temporary access\n\n## Procedure",
		)

	def test_a_chapter_the_body_never_opens_becomes_the_group_of_its_sections(self):
		chapter = "6. PROTOCOLS FOR CLINICAL NEPHROLOGY"
		contents = "\n".join(
			[
				"| S.No | CONTENTS | Pg No |",
				"|---|---|---|",
				"| 5 | Procedures for access | 96 |",
				"| 5.9 | Policies on reporting | 136 |",
				"| 6.1 | Protocols for clinical nephrology | 140 |",
				"| 6.2 | Procedures in dialysis | 158 |",
				"| 6.3 | Transplantation | 267 |",
				"| 6.3.3 | Policies for pre-transplant evaluation | 270 |",
			]
		)
		transplantation = (
			f"## {chapter}\n\n### 6.3.0 TRANSPLANTATION\n\nKidney transplants.\n\n"
			"## 6.3.2 Organ donation\n\nBrain death.\n\n## POLICIES FOR PRE-TRANSPLANT EVALUATION\n\n"
			"### 6.3.3.1 RECIPIENT WORKUP\n\nPreliminary evaluation."
		)
		pages = [
			(2, contents),
			(91, "# 5. PROCEDURES FOR ACCESS\n\n## 5.9 Policies on reporting\n\nReport incidents."),
			(137, "# 6.1 PROTOCOLS FOR CLINICAL NEPHROLOGY\n\n## 6.1.1 IgA nephropathy\n\nGive steroids."),
			(138, f"# {chapter}\n\n## 6.1.2 Lupus nephritis\n\nBiopsy first."),
			(155, f"## {chapter}\n\n### 6.2 PROCEDURES IN DIALYSIS\n\nThe dialysis unit."),
			(275, transplantation),
		]
		protocols = [chapter, "6.1 PROTOCOLS FOR CLINICAL NEPHROLOGY"]
		transplant = [chapter, "6.3 Transplantation"]
		evaluation = [*transplant, "6.3.3 Policies for pre-transplant evaluation"]
		self.assertEqual(
			[section.hierarchy_path for section in sectionize(pages)[1:]],
			[
				["5. PROCEDURES FOR ACCESS"],
				["5. PROCEDURES FOR ACCESS", "5.9 Policies on reporting"],
				[chapter],
				protocols,
				[*protocols, "6.1.1 IgA nephropathy"],
				[*protocols, "6.1.2 Lupus nephritis"],
				[chapter, "6.2 PROCEDURES IN DIALYSIS"],
				transplant,
				[*transplant, "6.3.0 TRANSPLANTATION"],
				[*transplant, "6.3.2 Organ donation"],
				evaluation,
				[*evaluation, "6.3.3.1 RECIPIENT WORKUP"],
			],
		)

	def test_a_never_opened_ancestor_without_a_known_title_groups_under_its_bare_number(self):
		pages = [
			(1, "# 5. CONSENTS\n\n## 5.5 Reports\n\nIssue reports."),
			(2, "### 5.6.1 General consents\n\nSign on admission.\n\n### 5.6.1 General consents\n\nWitness."),
			(3, "### 5.6.2 Surgical consents\n\nSign before surgery."),
		]
		group = ["5. CONSENTS", "5.6"]
		self.assertEqual(
			[section.hierarchy_path for section in sectionize(pages)],
			[
				["5. CONSENTS"],
				["5. CONSENTS", "5.5 Reports"],
				group,
				[*group, "5.6.1 General consents"],
				[*group, "5.6.2 Surgical consents"],
			],
		)

	def test_a_list_heading_numbered_like_the_next_chapter_stays_in_its_section(self):
		complications = (
			"## 6.2.1.4 PROTOCOL FOR VASCULAR ACCESS\n\n# IDENTIFYING AND MANAGING COMPLICATIONS\n\n"
			"## 4. AIR EMBOLISM\n\nClamp the line.\n\n# 7. HYPERKALEMIA\n\nGive calcium.\n\n"
			"## CENTRAL VENOUS CATHETER BLOCK\n\nUse urokinase."
		)
		pages = [
			(91, "# 5. PROCEDURES FOR ACCESS\n\n## 5.1 Policies for access\n\nRegister patients."),
			(137, "# 6. PROTOCOLS\n\n## 6.2 PROCEDURES IN DIALYSIS\n\n### 6.2.1 HEMODIALYSIS\n\nThe unit."),
			(167, complications),
			(172, "## 6.2.1.5 HEPATITIS B VACCINATION\n\nVaccinate."),
			(179, "## 6.2.1POLICIES FOR HEMODIALYSIS\n\n### 6.2.1.8 Emergency Dialysis\n\nDialyse now."),
			(180, "## 6.2.1 POLICIES FOR HEMODIALYSIS\n\n### 6.2.1.9 Temporary Access\n\nFemoral line."),
			(371, "# 7. PATIENT RIGHTS AND EDUCATION\n\n## 7.1 Privacy\n\nScreens are used."),
		]
		hemodialysis = ["6. PROTOCOLS", "6.2 PROCEDURES IN DIALYSIS", "6.2.1 HEMODIALYSIS"]
		access = [*hemodialysis, "6.2.1.4 PROTOCOL FOR VASCULAR ACCESS"]
		paths = {section.title: section.hierarchy_path for section in sectionize(pages)}
		self.assertEqual(paths["7. HYPERKALEMIA"], [*access, "7. HYPERKALEMIA"])
		self.assertEqual(paths["CENTRAL VENOUS CATHETER BLOCK"], [*access, "CENTRAL VENOUS CATHETER BLOCK"])
		self.assertEqual(
			paths["6.2.1.5 HEPATITIS B VACCINATION"], [*hemodialysis, "6.2.1.5 HEPATITIS B VACCINATION"]
		)
		self.assertEqual(paths["6.2.1.9 Temporary Access"], [*hemodialysis, "6.2.1.9 Temporary Access"])
		self.assertNotIn("6.2.1 POLICIES FOR HEMODIALYSIS", paths)

	def test_a_lettered_running_header_of_the_open_section_is_dropped(self):
		policies = "6.2.1 POLICIES FOR MANAGEMENT OF HEMODIALYSIS"
		introduction = (
			"### 6.2.1HEMODIALYSIS\n\n#### 6.2.1.aIntroduction to the unit\n\nThe unit has 40 machines."
		)
		icu = (
			"# ICU dialysis\n\nBedside dialysis.\n\n# 6.2.1.b POLICIES FOR MANAGEMENT OF HEMODIALYSIS\n\n"
			"## 6.2.1.1 PROTOCOL FOR INITIATING\n\nCheck consent."
		)
		pages = [
			(155, introduction),
			(157, icu),
			(179, f"## {policies}\n\n### 6.2.1.8 Emergency Dialysis\n\nDialyse within an hour."),
			(180, f"## {policies}\n\n### 6.2.1.9 Temporary Vascular Access\n\nUse a femoral line."),
		]
		sections = sectionize(pages)
		self.assertEqual(
			[section.title for section in sections],
			[
				"6.2.1 HEMODIALYSIS",
				"6.2.1.aIntroduction to the unit",
				"ICU dialysis",
				"6.2.1.1 PROTOCOL FOR INITIATING",
				"6.2.1.8 Emergency Dialysis",
				"6.2.1.9 Temporary Vascular Access",
			],
		)
		self.assertEqual(sections[2].markdown, "Bedside dialysis.")

	def test_a_bold_list_item_numbered_like_the_next_chapter_does_not_take_the_chapter(self):
		pages = [
			(91, "# 5. PROCEDURES FOR ACCESS\n\n## 5.1 Policies for access\n\nRegister patients."),
			(137, "# 6. PROTOCOLS\n\n## 6.2.1.4 PROTOCOL FOR VASCULAR ACCESS\n\nCannulate with care."),
			(169, "**6. PULMONARY EDEMA**\n\nGive oxygen.\n\n**7. HYPERKALEMIA**\n\nGive calcium."),
			(170, "## 6.2.1.5 HEPATITIS B VACCINATION\n\nVaccinate."),
			(
				371,
				"# **7. PATIENT RIGHTS AND EDUCATION** \n\nRights are displayed.\n\n# **7.1 Privacy**\n\nScreens.",
			),
		]
		sections = sectionize(pages)
		self.assertEqual(
			[section.hierarchy_path for section in sections if section.title.startswith("7")],
			[["7. PATIENT RIGHTS AND EDUCATION"], ["7. PATIENT RIGHTS AND EDUCATION", "7.1 Privacy"]],
		)
		self.assertIn("**7. HYPERKALEMIA**", sections[3].markdown)

	def test_a_misprinted_chapter_in_a_deep_number_is_read_as_the_current_chapter(self):
		kinship = (
			"## 6.5.3. PROCEDURES FOR TESTING\n\n### 6.5.3.1. KINSHIP TESTING PROTOCOL\n\nDNA test.\n\n"
			"#### 6.5.3.1.4. Turn-Around-Time:\n\nTwo weeks.\n\n"
			"#### 1.5.3.1.5. PATIENT'S RIGHTS & CONFIDENTIALITY\n\nReports are sealed."
		)
		endotoxin = (
			"## 6.5.3.2.0. Endotoxin Testing Protocol\n\nLAL assay.\n\n"
			"## 1.5.3.2.1 Pre Analytical Phase :\n\nCollect water.\n\n## 6.5.4 RECORDS MAINTAINED\n\nRegisters."
		)
		testing = "6.5.3. PROCEDURES FOR TESTING"
		protocol = [testing, "6.5.3.1. KINSHIP TESTING PROTOCOL"]
		endotoxin_group = [testing, "6.5.3.2. Endotoxin Testing Protocol"]
		self.assertEqual(
			[section.hierarchy_path for section in sectionize([(356, kinship), (361, endotoxin)])],
			[
				[testing],
				protocol,
				[*protocol, "6.5.3.1.4. Turn-Around-Time:"],
				[*protocol, "6.5.3.1.5. PATIENT'S RIGHTS & CONFIDENTIALITY"],
				endotoxin_group,
				[*endotoxin_group, "6.5.3.2.0. Endotoxin Testing Protocol"],
				[*endotoxin_group, "6.5.3.2.1 Pre Analytical Phase :"],
				["6.5.4 RECORDS MAINTAINED"],
			],
		)

	def test_html_tags_are_stripped_from_heading_titles(self):
		markdown = (
			"## 2.3. STAFF LIST as on 24<sup>th</sup> May 2018\n\nNames.\n\n"
			"## **<u>2.4 CODE RED PROTOCOL</u>** \n\nEvacuate."
		)
		self.assertEqual(
			[section.title for section in sectionize([(29, markdown)])],
			["2.3. STAFF LIST as on 24th May 2018", "2.4 CODE RED PROTOCOL"],
		)

	def test_clean_pages_drops_a_running_header_stitched_inside_a_table(self):
		header = "NEPHROLOGY MANUAL\n\nMAN/RPT/NEPH/001 | Ver.: 1 | Issue : 1 | Pg. {page} of 398\n\n"
		timeline = (
			"| Year | Milestone |\n|---|---|\n"
			"| 2005 | Nephrology Laboratory Started |\n"
			"| 2007 | DNA fingerprinting facility established to ascertain genetic relationship between |\n"
			"||NEPHROLOGY MANUAL<br>|\n"
			"||**MAN/RPT/NEPH/001**<br>**Ver.: 1**<br>**Issue : 1**<br>**Date:10/11/2023**<br>Pg.**14 of 398**|\n"
			"||transplant patient & prospective donor|\n"
			"|2008|First CAPD catheterization done by percutaneous method|"
		)
		header_box = (
			'<table>\n<tr>\n<th colspan="4">NEPHROLOGY MANUAL</th>\n</tr>\n<tr>\n'
			"<td>MAN/RPT/NEPH/001</td>\n<td>Ver.: 1</td>\n<td>Issue : 1</td>\n<td>Pg. 15 of 398</td>\n"
			"</tr>\n</table>\n\n"
		)
		pages = [
			(13, header.format(page=13) + timeline),
			(14, header.format(page=14) + "# Education\n\nTwo programmes."),
			(15, header_box + "Every staff member keeps this manual correct."),
			(16, header.format(page=16) + "Closing notes."),
		]
		cleaned = dict(clean_pages(pages))
		self.assertEqual(
			cleaned[13],
			"| Year | Milestone |\n|---|---|\n"
			"| 2005 | Nephrology Laboratory Started |\n"
			"| 2007 | DNA fingerprinting facility established to ascertain genetic relationship between "
			"transplant patient & prospective donor |\n"
			"|2008|First CAPD catheterization done by percutaneous method|",
		)
		self.assertEqual(cleaned[15], "Every staff member keeps this manual correct.")

	def test_clean_pages_stitches_a_continuation_that_lost_an_empty_column_and_its_header(self):
		checklist = (
			"### PRE-OPERATIVE CHECKLIST FOR PD NURSE\n\n<table>\n<tr>\n<th></th>\n<th>Tick (√)</th>\n<th></th>\n</tr>\n"
			"<tr>\n<td>PD education material given in patient's own language\n<ul>\n"
			"<li>Introductory PD pamphlet</li>\n<li>PD patient information sheet</li>\n</ul>\n</td>\n"
			"<td></td>\n<td></td>\n</tr>\n"
			"<tr>\n<td>Patient's ability to do CAPD ensured</td>\n<td></td>\n<td></td>\n</tr>\n</table>\n\n212"
		)
		continuation = (
			"| Care-giver identified | Specify |\n|---|---|\n"
			"| Dedicated PD area at home identified | |\n"
			"| Date of surgery decided | Date: |\n\n"
			"Signature of the PD nurse."
		)
		cleaned = dict(clean_pages([(212, checklist), (213, continuation)]))
		self.assertEqual(
			cleaned[212],
			"### PRE-OPERATIVE CHECKLIST FOR PD NURSE\n\n|  | Tick (√) |  |\n|---|---|---|\n"
			"| PD education material given in patient's own language<br>• Introductory PD pamphlet"
			"<br>• PD patient information sheet |  |  |\n"
			"| Patient's ability to do CAPD ensured |  |  |\n"
			"| Care-giver identified |  | Specify |\n"
			"| Dedicated PD area at home identified |  |  |\n"
			"| Date of surgery decided |  | Date: |",
		)
		self.assertEqual(cleaned[213], "Signature of the PD nurse.")

	def test_clean_pages_lays_contents_lines_out_as_the_contents_table_they_continue(self):
		contents_table = (
			"# CONTENTS\n\n| S.No | CONTENTS | Pg No |\n|---|---|---|\n"
			"| 3.5.4 | Fellow in Interventional Nephrology | 46 |\n"
			"| 3.5.5 | Responsibilities of Dialysis Registrar | 47 |"
		)
		contents_lines = (
			"3.5.6 Transplant registrar 50\n3.5.7 Fellow in Renal Transplantation 51\n3.6 Nursing staff 59\n"
			"3.6.1 Nurse manager 57\n3.9.1 Hospital Attendant -Posted in clinical Area (A.K. Lab) 88\n"
			"4 Records maintained 93"
		)
		cleaned = dict(clean_pages([(2, contents_table), (3, contents_lines)]))
		self.assertEqual(
			cleaned[2],
			"# CONTENTS\n\n| S.No | CONTENTS | Pg No |\n|---|---|---|\n"
			"| 3.5.4 | Fellow in Interventional Nephrology | 46 |\n"
			"| 3.5.5 | Responsibilities of Dialysis Registrar | 47 |\n"
			"| 3.5.6 | Transplant registrar | 50 |\n"
			"| 3.5.7 | Fellow in Renal Transplantation | 51 |\n"
			"| 3.6 | Nursing staff | 59 |\n"
			"| 3.6.1 | Nurse manager | 57 |\n"
			"| 3.9.1 | Hospital Attendant -Posted in clinical Area (A.K. Lab) | 88 |\n"
			"| 4 | Records maintained | 93 |",
		)
		self.assertEqual(cleaned[3], "")

	def _breadcrumb_pages(self):
		topics = [
			("Administering Medicines", "Five rights"),
			("Administering Medicines", "IV administration"),
			("Controlled Drugs", "Storage and keys"),
			("Controlled Drugs", "Register entries"),
		]
		pages = []
		for index, (chapter, topic) in enumerate(topics):
			opening = 2 * index + 1
			pages.append(
				(
					opening,
					f"Repeat Prescribing Protocol\n\nPage {opening}\n\n{chapter}  >  {topic}\n\n"
					f"# {topic}\n\nPractice for {topic.lower()}.",
				)
			)
			pages.append((opening + 1, f"# {topic} (continued)\n\nMore on {topic.lower()}."))
		return pages

	def test_clean_pages_strips_a_page_label_at_the_page_edge(self):
		cleaned = dict(clean_pages(self._breadcrumb_pages()))
		self.assertNotIn("Page 1", cleaned[1])
		self.assertNotIn("Page 5", cleaned[5])

	def test_a_breadcrumb_running_header_nests_the_section_under_its_chapter(self):
		secs = sectionize(clean_pages(self._breadcrumb_pages()))
		paths = {s.title: s.hierarchy_path for s in secs}
		self.assertEqual(paths["Five rights"], ["Administering Medicines", "Five rights"])
		self.assertEqual(paths["IV administration"], ["Administering Medicines", "IV administration"])
		self.assertEqual(paths["Register entries"], ["Controlled Drugs", "Register entries"])
		self.assertEqual([s.title for s in secs].count("Administering Medicines"), 1)

	def test_a_breadcrumb_needs_a_matching_heading_below_it(self):
		pages = [
			(1, "Open Settings  >  Users to add staff.\n\n# Users\n\nbody"),
			(2, "Open Settings  >  Roles to add roles.\n\n# Roles\n\nbody"),
		]
		cleaned = dict(clean_pages(pages))
		self.assertIn("Open Settings  >  Users to add staff.", cleaned[1])

	def test_a_continued_heading_folds_into_the_open_section(self):
		secs = sectionize(clean_pages(self._breadcrumb_pages()))
		titles = [s.title for s in secs]
		self.assertFalse(any("continued" in title for title in titles))
		five_rights = next(s for s in secs if s.title == "Five rights")
		self.assertIn("More on five rights.", five_rights.markdown)
		self.assertEqual((five_rights.page_start, five_rights.page_end), (1, 2))

	def test_a_continued_from_previous_page_heading_is_not_a_section(self):
		pages = [
			(1, "# Abbreviations\n\nIV: intravenous"),
			(2, "# Continued from the previous page.\n\nPO: oral"),
		]
		secs = sectionize(pages)
		self.assertEqual([s.title for s in secs], ["Abbreviations"])
		self.assertIn("PO: oral", secs[0].markdown)

	def test_a_numbered_heading_after_bare_step_numbers_is_a_step_not_a_chapter(self):
		method = (
			"# The Method\n\nIntro.\n\n### 1\n\n## Build a fresh bench\n\nNever upgrade in place.\n\n"
			"### 2\n\n## Restore a backup\n\nAlways restore fresh.\n\n## 3 Run bench migrate\n\n"
			"Expect failures.\n\n4\n\n## Read the whole log\n\nA clean exit is not enough."
		)
		pages = [
			(2, method),
			(3, "# Preparing the New Bench\n\nSet up the environment.\n\n## The Apps\n\nList the apps."),
		]
		secs = sectionize(pages)
		paths = {s.title: s.hierarchy_path for s in secs}
		self.assertEqual(paths["3 Run bench migrate"], ["The Method", "3 Run bench migrate"])
		self.assertEqual(paths["Preparing the New Bench"], ["Preparing the New Bench"])
		self.assertEqual(paths["The Apps"], ["Preparing the New Bench", "The Apps"])


class TestEmptySectionsAreFlagged(IntegrationTestCase):
	def test_section_without_markdown_is_chunked_as_title_only(self):
		rows = [
			{
				"name": "SEC-EMPTY",
				"source_document": "SD-1",
				"title": "Concessional tax rates under section 115BAC(1A)",
				"hierarchy_path": "Basic Concepts",
				"markdown": "",
				"page_start": 8,
				"page_end": 8,
			},
			{
				"name": "SEC-BODY",
				"source_document": "SD-1",
				"title": "Conditions",
				"hierarchy_path": "Basic Concepts > Conditions",
				"markdown": "The conditions are as follows.",
				"page_start": 8,
				"page_end": 8,
			},
		]
		chunks = build_chunks(rows, {"SD-1": {"title": "Referencer", "project": "PRJ-1"}}, {})
		self.assertEqual([chunk.section for chunk in chunks], ["SEC-EMPTY", "SEC-BODY"])
		self.assertEqual([chunk.title_only for chunk in chunks], [True, False])
		self.assertEqual(chunks[0].text, "Concessional tax rates under section 115BAC(1A)")


class TestSectionizeIntegration(IntegrationTestCase):
	def _sections(self, sd):
		return frappe.get_all(
			"Source Section",
			filters={"source_document": sd},
			fields=[
				"name",
				"title",
				"level",
				"parent_source_section",
				"hierarchy_path",
				"is_group",
				"lft",
				"rgt",
				"page_start",
				"page_end",
			],
			order_by="lft asc",
		)

	def test_parse_builds_section_tree(self):
		path = Path(tempfile.mkdtemp()) / "sample.pdf"
		_make_sample_pdf(str(path))
		sd = parse_pdf(str(path), title="Sectionize Test")

		secs = self._sections(sd)
		self.assertTrue(secs, "parse produced no sections")
		roots = [s for s in secs if not s.parent_source_section]
		self.assertTrue(roots)
		for s in secs:
			self.assertGreaterEqual(s.level, 1)
			self.assertTrue(s.hierarchy_path)
			self.assertLess(s.lft, s.rgt)
		titles = " ".join(s.title for s in secs)
		self.assertIn("Procedures", titles)

	def test_remediation_rebuilds_tree_over_adopted_markdown(self):
		path = Path(tempfile.mkdtemp()) / "sample.pdf"
		_make_sample_pdf(str(path))
		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
		):
			sd = parse_pdf(str(path), title="Sectionize Remediate Test")

		before = {s.name for s in self._sections(sd)}
		self.assertTrue(before)

		with (
			patch("wikify.engine.llm.has_openrouter", return_value=True),
			patch("wikify.engine.llm.chat_completion", side_effect=_fake_chat),
			patch("wikify.engine.remediate.clean_markdown", side_effect=lambda md, model=None: md),
			patch("wikify.engine.remediate.vlm.parse_page_image", return_value=_MERMAID),
		):
			result = remediate_pdf(sd, str(path), scope="all")

		after = self._sections(sd)
		self.assertTrue(after, "remediation left an empty tree")
		self.assertEqual(result["sections"], len(after))
		self.assertFalse(before & {s.name for s in after}, "old section rows not replaced")
		self.assertTrue(any("Procedures" in s.title for s in after))


def _tree_section(title, path):
	return Section(
		title=title,
		level=len(path),
		hierarchy_path=path,
		page_start=1,
		page_end=1,
		markdown=f"body of {title}",
	)


def _parents_by_hierarchy_path(sections):
	path_to_index = {}
	parents = []
	for index, section in enumerate(sections):
		parents.append(path_to_index.get(tuple(section.hierarchy_path[:-1])))
		path_to_index[tuple(section.hierarchy_path)] = index
	return parents


class TestSectionTreeKeying(IntegrationTestCase):
	def setUp(self):
		self.sd = frappe.get_doc({"doctype": "Source Document", "title": "Tree Keying Test"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(_cleanup.delete_document, self.sd.name)

	def _rows(self):
		return frappe.get_all(
			"Source Section",
			filters={"source_document": self.sd.name},
			fields=["name", "title", "parent_source_section", "is_group", "sort_order"],
			order_by="sort_order asc",
		)

	def _children_of(self, rows, name):
		return [row.title for row in rows if row.parent_source_section == name]

	def test_duplicate_sibling_titles_keep_their_own_children(self):
		store.replace_sections(
			self.sd.name,
			[
				_tree_section("Chapter", ["Chapter"]),
				_tree_section("Procedure", ["Chapter", "Procedure"]),
				_tree_section("First steps", ["Chapter", "Procedure", "First steps"]),
				_tree_section("Procedure", ["Chapter", "Procedure"]),
				_tree_section("Second steps", ["Chapter", "Procedure", "Second steps"]),
			],
		)
		rows = self._rows()
		first, second = rows[1], rows[3]
		self.assertNotEqual(first.name, second.name)
		self.assertEqual(self._children_of(rows, first.name), ["First steps"])
		self.assertEqual(self._children_of(rows, second.name), ["Second steps"])
		self.assertEqual([first.is_group, second.is_group], [1, 1])

	def test_repeated_root_titles_do_not_collapse(self):
		sections = []
		for index in range(35):
			sections.append(_tree_section("NEPHROLOGY MANUAL", ["NEPHROLOGY MANUAL"]))
			sections.append(_tree_section(f"Policy {index}", ["NEPHROLOGY MANUAL", f"Policy {index}"]))
		store.replace_sections(self.sd.name, sections)

		rows = self._rows()
		roots = [row for row in rows if not row.parent_source_section]
		self.assertEqual(len(roots), 35)
		self.assertEqual(len({row.name for row in roots}), 35)
		for index, root in enumerate(roots):
			self.assertEqual(self._children_of(rows, root.name), [f"Policy {index}"])
			self.assertEqual(root.is_group, 1)

	def test_childless_section_sharing_a_title_is_not_a_group(self):
		store.replace_sections(
			self.sd.name,
			[
				_tree_section("Definition", ["Definition"]),
				_tree_section("Scope", ["Definition", "Scope"]),
				_tree_section("Definition", ["Definition"]),
			],
		)
		rows = self._rows()
		self.assertEqual([row.is_group for row in rows], [1, 0, 0])

	def test_unambiguous_tree_matches_the_hierarchy_path_keying(self):
		sections = [
			_tree_section("1. Alpha", ["1. Alpha"]),
			_tree_section("1.1 Alpha-One", ["1. Alpha", "1.1 Alpha-One"]),
			_tree_section("1.1.1 Alpha-Deep", ["1. Alpha", "1.1 Alpha-One", "1.1.1 Alpha-Deep"]),
			_tree_section("1.2 Alpha-Two", ["1. Alpha", "1.2 Alpha-Two"]),
			_tree_section("2. Beta", ["2. Beta"]),
			_tree_section("2.1 Beta-One", ["2. Beta", "2.1 Beta-One"]),
		]
		self.assertEqual(
			store.resolve_parent_indexes(sections),
			_parents_by_hierarchy_path(sections),
		)

		store.replace_sections(self.sd.name, sections)
		rows = self._rows()
		by_title = {row.title: row for row in rows}
		self.assertEqual(
			[row.parent_source_section for row in rows],
			[
				None,
				by_title["1. Alpha"].name,
				by_title["1.1 Alpha-One"].name,
				by_title["1. Alpha"].name,
				None,
				by_title["2. Beta"].name,
			],
		)
		self.assertEqual([row.is_group for row in rows], [1, 1, 0, 0, 1, 0])

	def test_orphan_depth_without_a_parent_stays_a_root(self):
		sections = [_tree_section("Deep", ["Missing", "Deep"])]
		self.assertEqual(store.resolve_parent_indexes(sections), [None])
		store.replace_sections(self.sd.name, sections)
		self.assertEqual([row.parent_source_section for row in self._rows()], [None])

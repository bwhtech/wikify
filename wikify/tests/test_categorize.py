import json
import unittest

from wikify.engine.categorize import FilterSpec, build_outline, build_sample, suggest

FILTERS = [
	FilterSpec("Department", values=["Student Affairs", "Finance"]),
	FilterSpec("Campus", allow_multiple=True, values=["North Campus"]),
	FilterSpec("Category", allow_multiple=True, ai_can_add=True, values=["Hostel"]),
]


def pick(filter_name, value, page_no=1, evidence="quote", is_new=False):
	return {"filter": filter_name, "value": value, "is_new": is_new, "page_no": page_no, "evidence": evidence}


def run(*picks, filters=FILTERS):
	return suggest("Handbook", "outline", "text", filters, lambda prompt: json.dumps({"picks": list(picks)}))


def picked(suggestion):
	return [(found.filter, found.value, found.is_new) for found in suggestion.picks]


class TestSuggest(unittest.TestCase):
	def test_a_case_or_space_mismatch_maps_to_the_existing_value(self):
		suggestion = run(pick("department", "student  AFFAIRS"), pick("Category", "hostel", is_new=True))

		self.assertEqual(
			picked(suggestion), [("Department", "Student Affairs", False), ("Category", "Hostel", False)]
		)

	def test_a_new_value_on_a_closed_filter_is_dropped_and_reported(self):
		suggestion = run(pick("Campus", "Riverside Campus", is_new=True))

		self.assertEqual(suggestion.picks, [])
		self.assertEqual(suggestion.skipped, [{"filter": "Campus", "value": "Riverside Campus"}])

	def test_at_most_two_new_values_per_filter(self):
		suggestion = run(*(pick("Category", label) for label in ("Mess", "Curfew", "Visitors", "Hostel")))

		self.assertEqual(
			picked(suggestion),
			[("Category", "Mess", True), ("Category", "Curfew", True), ("Category", "Hostel", False)],
		)

	def test_a_single_value_filter_keeps_the_first_pick(self):
		suggestion = run(pick("Department", "Finance"), pick("Department", "Student Affairs"))

		self.assertEqual(picked(suggestion), [("Department", "Finance", False)])

	def test_a_pick_without_a_page_or_a_quote_is_dropped(self):
		suggestion = run(
			pick("Department", "Finance", page_no=None), pick("Campus", "North Campus", evidence="")
		)

		self.assertEqual(suggestion.picks, [])

	def test_the_quote_is_cut_to_160_characters(self):
		suggestion = run(pick("Department", "Finance", evidence="word " * 60))

		self.assertEqual(len(suggestion.picks[0].evidence), 160)

	def test_unknown_filters_duplicates_and_bad_json_are_ignored(self):
		suggestion = run(
			pick("Budget", "High"), pick("Campus", "North Campus"), pick("Campus", "north campus")
		)
		self.assertEqual(picked(suggestion), [("Campus", "North Campus", False)])

		broken = suggest("Handbook", "", "", FILTERS, lambda prompt: "not json")
		self.assertEqual(broken.picks, [])

	def test_no_filters_means_no_model_call(self):
		def fail(prompt):
			raise AssertionError("called the model")

		self.assertEqual(suggest("Handbook", "", "", [], fail).picks, [])

	def test_the_prompt_lists_each_filter_with_its_rules(self):
		prompts = []
		suggest("Handbook", "outline", "text", FILTERS, lambda prompt: prompts.append(prompt) or "{}")

		self.assertIn(
			"- Department (one value, existing values only). Values: Student Affairs; Finance", prompts[0]
		)
		self.assertIn("- Category (more than one value, new values allowed). Values: Hostel", prompts[0])


class TestDocumentText(unittest.TestCase):
	def test_outline_indents_by_level_and_keeps_200_lines(self):
		sections = [{"title": f"Part {n}", "level": 2, "page_start": n, "page_end": n} for n in range(250)]

		outline = build_outline(sections).splitlines()

		self.assertEqual(len(outline), 200)
		self.assertEqual(outline[1], "  Part 1 (p.1-1)")

	def test_sample_takes_three_pages_then_first_paragraphs(self):
		pages = [(n, f"page {n} text") for n in range(1, 6)]
		top = [{"title": "Rules", "page_start": 4, "markdown": "# Rules\n\nResidents keep quiet.\n\nMore."}]

		sample = build_sample(pages, top)

		self.assertIn("--- Page 3 ---", sample)
		self.assertNotIn("--- Page 4 ---", sample)
		self.assertIn("--- Rules (p.4) ---\nResidents keep quiet.", sample)
		self.assertLessEqual(len(build_sample([(1, "x" * 20_000)], [])), 12_000)

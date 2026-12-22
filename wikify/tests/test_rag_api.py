# Copyright (c) 2026, BWH and contributors
# For license information, please see license.txt
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from wikify.agent import context as agent_context
from wikify.agent.registry import build_default_registry
from wikify.api import permission
from wikify.api import rag as api_rag
from wikify.rag import events as rag_events
from wikify.rag import index as rag_index
from wikify.rag import rerank as rag_rerank
from wikify.rag import search as rag_search
from wikify.rag.search import Hit


def make_hit(
	title: str = "Backend Engineer",
	score: float = 0.03,
	rerank_score: float | None = None,
	vector_score: float | None = None,
) -> Hit:
	return Hit(
		chunk_id=f"{title}::0",
		section=f"sec-{title}",
		source_document="doc-1",
		document_title="Handbook",
		title=title,
		text=f"{title} body text.",
		hierarchy_path=f"Roles > {title}",
		page_start=3,
		page_end=4,
		wiki_route=None,
		wikify_import=None,
		score=score,
		rerank_score=rerank_score,
		vector_score=vector_score,
	)


def make_project(label: str):
	return frappe.get_doc(
		{"doctype": "Wikify Project", "project_name": f"{label} {frappe.generate_hash(length=6)}"}
	).insert()


class TestRagApi(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("RAG API Test")

	def test_search_rejects_an_empty_query(self):
		with self.assertRaises(frappe.ValidationError):
			api_rag.search("   ")

	def test_search_passes_the_acl_list_into_the_store(self):
		with (
			patch.object(rag_search, "search", return_value=[]) as search,
			patch.object(api_rag, "readable_projects", return_value=["PRJ-ONLY-THIS"]),
		):
			result = api_rag.search("anything")
		self.assertEqual(search.call_args.kwargs["allowed_projects"], ["PRJ-ONLY-THIS"])
		self.assertEqual(result["hits"], [])

	def test_reading_an_unreadable_project_is_refused(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			api_rag.search("anything", project=self.project.name)
		with self.assertRaises(frappe.PermissionError):
			api_rag.reindex(self.project.name)
		self.assertEqual(api_rag.readable_projects(), [])

	def test_reindex_enqueues_on_the_long_queue(self):
		with patch.object(frappe, "enqueue", return_value=SimpleNamespace(id="job-1")) as enqueue:
			result = api_rag.reindex(self.project.name)
		self.assertEqual(result["job"], "job-1")
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.args[0], "wikify.rag.index.rebuild_project")

	def test_index_status_scans_the_readable_projects_once(self):
		stats = {"chunks": 6, "sections": 4, "documents": 2, "indexed_at": "2026-01-01 00:00:00", "dim": 256}
		with (
			patch.object(api_rag, "readable_projects", return_value=["a", "b"]),
			patch.object(api_rag.rag_index, "index_stats", return_value=stats) as index_stats,
			patch.object(api_rag, "is_stale", return_value=False),
		):
			result = api_rag.index_status()
		index_stats.assert_called_once_with(["a", "b"])
		self.assertEqual(result["chunks"], 6)
		self.assertEqual(result["sections"], 4)
		self.assertFalse(result["stale"])


class TestIndexStatsAcl(IntegrationTestCase):
	def test_an_omitted_scope_throws_instead_of_counting_the_whole_site(self):
		with self.assertRaises(frappe.ValidationError):
			rag_index.index_stats()

	def test_none_is_not_an_opt_out(self):
		with self.assertRaises(frappe.ValidationError):
			rag_index.index_stats(None)

	def test_all_projects_is_the_deliberate_opt_out(self):
		totals = rag_index.index_stats(rag_search.ALL_PROJECTS)
		self.assertIn("chunks", totals)

	def test_an_empty_acl_counts_nothing(self):
		self.assertEqual(rag_index.index_stats([])["chunks"], 0)


class TestHiddenDocuments(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("Hidden Documents")
		self.document = frappe.get_doc(
			{
				"doctype": "Source Document",
				"title": "Hidden Documents Doc",
				"page_count": 1,
				"project": self.project.name,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_an_unscoped_read_excludes_documents_the_user_cannot_see(self):
		frappe.set_user("Guest")
		hidden = permission.hidden_documents()
		self.assertIn(self.document.name, hidden)

	def test_a_project_less_document_stays_visible(self):
		orphan = frappe.get_doc(
			{"doctype": "Source Document", "title": "No Project Doc", "page_count": 1}
		).insert(ignore_permissions=True)
		frappe.set_user("Guest")
		self.assertNotIn(orphan.name, permission.hidden_documents())


class TestAgentProjectScope(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("Agent Scope")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_readable_project_still_resolves_by_title(self):
		ctx = agent_context.Ctx(session="S", user="Administrator")
		self.assertEqual(ctx.default_project(self.project.project_name), self.project.name)

	def test_an_unreadable_project_does_not_resolve_by_title(self):
		frappe.set_user("Guest")
		ctx = agent_context.Ctx(session="S", user="Guest", project=None)
		self.assertIsNone(ctx.default_project(self.project.project_name))
		self.assertIsNone(ctx.default_project(self.project.name))


class TestRagApiAgainstTheRealIndex(IntegrationTestCase):
	def setUp(self):
		from wikify.rag import index as rag_index

		self.project = make_project("RAG Integration")
		self.document = frappe.get_doc(
			{"doctype": "Source Document", "title": "Integration Handbook", "project": self.project.name}
		).insert()
		self.section = frappe.get_doc(
			{
				"doctype": "Source Section",
				"source_document": self.document.name,
				"title": "Zarquon Protocol",
				"hierarchy_path": "Protocols > Zarquon Protocol",
				"page_start": 1,
				"page_end": 1,
				"markdown": "The Zarquon protocol requires two witnesses and a countersigned waiver.",
			}
		).insert()
		rag_index.upsert_section(self.section.name)
		self.addCleanup(rag_index.drop_section, self.section.name)

	def test_search_finds_an_indexed_section(self):
		result = api_rag.search("zarquon protocol witnesses", project=self.project.name)
		self.assertEqual(result["hits"][0]["section"], self.section.name)
		self.assertEqual(result["hits"][0]["document_title"], "Integration Handbook")

	def test_a_project_outside_the_acl_returns_nothing(self):
		result = api_rag.search("zarquon protocol witnesses", project=self.project.name)
		self.assertTrue(result["hits"])
		with patch.object(api_rag, "readable_projects", return_value=["some-other-project"]):
			blocked = api_rag.search("zarquon protocol witnesses")
		self.assertEqual(blocked["hits"], [])


class TestRagAgentTool(IntegrationTestCase):
	def test_semantic_search_is_registered(self):
		tool = build_default_registry()["semantic_search"]
		self.assertEqual(tool.side, "server")
		self.assertFalse(tool.confirm)
		self.assertFalse(tool.mutates)

	def test_tool_reuses_the_api(self):
		from wikify.agent.context import Ctx
		from wikify.agent.tools import retrieve

		payload = {"hits": [make_hit(rerank_score=9.0).as_dict()], "mode": "hybrid"}
		with patch.object(api_rag, "search", return_value=payload) as search:
			output = retrieve.semantic_search(Ctx(session="s", user="Administrator"), {"query": "roles"})
		search.assert_called_once()
		self.assertIn("no wiki page", output)

	def test_a_hit_names_the_wiki_page_to_read(self):
		from wikify.agent.tools import retrieve

		hit = make_hit(rerank_score=9.0).as_dict()
		with patch.object(frappe, "get_all", return_value=((hit["section"], "page-1"),)):
			self.assertIn("wiki page `page-1`", retrieve.format_hits([hit], "hybrid"))


class TestReindexHook(IntegrationTestCase):
	def setUp(self):
		self.project = make_project("RAG Hook Test")
		self.document = frappe.get_doc(
			{"doctype": "Source Document", "title": "Hooked", "project": self.project.name}
		).insert()
		self.section = frappe.get_doc(
			{"doctype": "Source Section", "source_document": self.document.name, "title": "A section"}
		).insert()
		frappe.cache().delete_value(rag_events.pending_key(self.project.name))

	def test_changes_coalesce_into_one_queued_rebuild(self):
		with (
			patch.object(rag_events, "indexing_suspended", return_value=False),
			patch.object(frappe, "enqueue") as enqueue,
		):
			rag_events.queue_reindex(self.section)
			rag_events.queue_reindex(self.section)
			rag_events.queue_reindex(self.section)
		self.assertEqual(enqueue.call_count, 1)
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.kwargs["project"], self.project.name)
		self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

	def test_the_next_change_requeues_once_the_job_has_started(self):
		with (
			patch.object(rag_events, "indexing_suspended", return_value=False),
			patch.object(frappe, "enqueue") as enqueue,
		):
			rag_events.queue_reindex(self.section)
			# The job commits; a real commit would keep this test's rows on the site.
			with patch("wikify.rag.index.rebuild_project"), patch.object(frappe.db, "commit"):
				rag_events.rebuild_pending_project(self.project.name)
			rag_events.queue_reindex(self.section)
		self.assertEqual(enqueue.call_count, 2)

	def test_bulk_pipeline_runs_do_not_enqueue(self):
		with patch.object(frappe, "enqueue") as enqueue:
			rag_events.queue_reindex(self.section)
		enqueue.assert_not_called()


class TestSilentRerankFailure(IntegrationTestCase):
	QUESTION = "what are the slab rates under section 115BAC(1A)"

	def retrieved(self, vector_score: float | None = None) -> list[Hit]:
		return [
			make_hit("I. INCOME TAX RATES", vector_score=vector_score),
			make_hit("II. SURCHARGE", vector_score=vector_score),
		]

	def rerank(self, scores: list[float], vector_score: float | None = None) -> list[Hit]:
		with patch.object(rag_rerank, "scores", return_value=scores):
			return rag_search.rerank_hits(self.QUESTION, self.retrieved(vector_score))

	def test_an_all_zero_verdict_keeps_the_fusion_order(self):
		hits = self.rerank([0.0, 0.0])
		self.assertEqual([hit.title for hit in hits], ["I. INCOME TAX RATES", "II. SURCHARGE"])

	def test_an_identical_non_zero_verdict_is_discarded(self):
		hits = self.rerank([5.0, 5.0])
		self.assertEqual([hit.rerank_score for hit in hits], [None, None])

	def test_a_real_ranking_still_reorders(self):
		hits = self.rerank([2.0, 9.0])
		self.assertEqual([hit.title for hit in hits], ["II. SURCHARGE", "I. INCOME TAX RATES"])

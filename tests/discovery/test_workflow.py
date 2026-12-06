from datetime import date, datetime, UTC
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from research_gap.discovery.contracts import (
    DiscoveryRequest, Limits, Page, Proposal, Query, Record, SearchAttempt, SOURCES,
)
from research_gap.discovery.planner import ModelReply, ModelUnavailable, RESERVED_TOKENS
from research_gap.discovery.providers import SearchError
from research_gap.discovery.repository import Journal
from research_gap.discovery.workflow import Discovery, operation
from research_gap.jobs.api import create_app
from research_gap.jobs.contracts import JobIds, SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.jobs.worker import DiscoveryWorker


class Clock:
    now = 1_800_000_000.0

    def __call__(self):
        return self.now

    def wait(self, duration):
        self.now += duration


class TestRanker:
    identity = "frozen-score"

    def score(self, idea, texts):
        return [0.75 if "latency" in text else -0.1 for text in texts]


class ScriptedPlanner:
    identity = "scripted-planner"

    def __init__(self, clarify=False):
        self.clarify = clarify

    def propose(self, context, timeout):
        if self.clarify and not context["clarification_answer"]:
            return ModelReply(proposal=Proposal(objective="Latency", clarification="Which device?"), tokens=6)
        query = "device delay" if context["used_search_terms"] else "edge latency"
        return ModelReply(proposal=Proposal(objective="Latency", concepts=("latency",),
                           queries=(Query(terms=query, facet="metric"),)), tokens=8)


class FrozenProvider:
    min_interval = 0.0

    def __init__(self, source, callback, calls):
        self.source, self.callback, self.calls = source, callback, calls

    def filters(self, request):
        return {"date_from": request.session.date_from.isoformat()} if request.session.date_from else {}

    def fetch(self, request, query, cursor, timeout):
        self.calls.append((self.source, query.terms, cursor))
        return self.callback(self.source, query.terms, cursor)


def shared(source):
    return Record(source=source, work_id=f"{source}-1", doi="10.1234/shared",
                  title="edge latency", published="2024-02-01")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory) / "local.sqlite"
        self.repository = JobRepository(self.path)
        self.repository.initialize()
        self.clock = Clock()
        self.calls = []

    def adapters(self, callback):
        return tuple(FrozenProvider(source, callback, self.calls) for source in SOURCES)

    def journal(self, limits=None):
        ids = self.repository.submit(SubmitResearch(idea="edge latency", date_from=date(2024, 1, 1)))
        self.repository.claim()
        request = DiscoveryRequest(session=self.repository.session(ids), job_id=ids.job_id,
                                   limits=limits or Limits())
        return Journal(self.repository, ids, request, self.clock)

    def run_search(self, journal, callback, model=None):
        return Discovery(journal, self.adapters(callback), TestRanker(),
                         model or ScriptedPlanner(), self.clock.wait).run()

    def test_revision_preserves_constraints_and_shared_study_provenance(self):
        result = self.run_search(self.journal(), lambda source, *_: Page(records=(shared(source),)))
        self.assertEqual(result.status, "complete")
        self.assertEqual([plan.queries[0].terms for plan in result.plans], ["edge latency", "device delay"])
        self.assertEqual(result.plans[1].parent, 0)
        self.assertEqual(result.provider_calls, 6)
        self.assertEqual(result.model_tokens, 16)
        self.assertEqual([call[0] for call in self.calls[:3]], list(SOURCES))
        self.assertEqual(len(result.selected), 1)
        self.assertEqual(len(result.selected[0].versions), 3)
        self.assertTrue(all(search.filters == {"date_from": "2024-01-01"} for search in result.searches))

    def test_one_healthy_source_and_one_failed_source_rotations(self):
        for source in SOURCES:
            for sole_survivor in (False, True):
                with self.subTest(source=source, sole_survivor=sole_survivor):
                    def respond(current, *_):
                        if (current == source) != sole_survivor:
                            raise SearchError("authentication_rejected")
                        return Page(records=(shared(current),))
                    result = self.run_search(self.journal(), respond)
                    self.repository.fail(JobIds(job_id=result.job_id, session_id=result.session_id), "reset")
                    self.assertEqual(result.status, "partial")
                    self.assertEqual(len(result.selected), 1)
                    self.assertEqual(result.coverage[source].status, "complete" if sole_survivor else "failed")

    def test_empty_sources_and_total_outage_have_distinct_outcomes(self):
        journal = self.journal()
        result = self.run_search(journal, lambda *_: Page())
        self.assertEqual((result.status, result.selected, result.shortfall), ("complete", (), 25))
        self.repository.fail(journal.ids, "reset")
        def outage(*_):
            raise SearchError("timeout", True)
        result = self.run_search(self.journal(), outage)
        self.assertEqual((result.status, result.stop_reason), ("failed", "no_provider_page"))

    def test_rate_limit_retries_after_other_sources_and_page_failure_keeps_hits(self):
        def respond(source, query, cursor):
            if source == "openalex" and cursor:
                raise SearchError("timeout", True)
            if source == "openalex" and self.calls.count((source, query, cursor)) == 1:
                raise SearchError("rate_limited", True, 2)
            return Page(records=(shared(source),), next_cursor="second" if source == "openalex" else None)
        result = self.run_search(self.journal(Limits(calls=6)), respond)
        self.assertEqual(self.calls[:3], [(source, "edge latency", None) for source in SOURCES])
        self.assertEqual((len(result.selected), result.provider_calls), (1, 6))
        self.assertEqual(result.coverage["openalex"].status, "partial")
        self.assertGreaterEqual(result.elapsed_seconds, 2)

    def test_retry_delay_past_deadline_keeps_healthy_sources(self):
        def respond(source, *_):
            if source == "openalex":
                raise SearchError("rate_limited", True, 30)
            return Page(records=(shared(source),))
        result = self.run_search(self.journal(Limits(seconds=10, calls=3)), respond)
        self.assertEqual(result.provider_calls, 3)
        self.assertEqual(result.coverage["openalex"].status, "failed")
        self.assertEqual(len(result.selected), 1)

    def test_repeated_cursor_is_reported_and_not_fetched_twice(self):
        def respond(source, *_):
            return Page(records=(shared(source),), next_cursor="repeated" if source == "openalex" else None)
        result = self.run_search(self.journal(Limits(pages=5, calls=4)), respond)
        self.assertEqual(result.coverage["openalex"].status, "partial")
        self.assertIn("repeated_cursor", result.coverage["openalex"].reasons)
        self.assertEqual(self.calls.count(("openalex", "edge latency", "repeated")), 1)

    def test_fallback_after_malformed_model_response_and_global_budget(self):
        class Unavailable(ScriptedPlanner):
            def propose(self, context, timeout):
                raise ModelUnavailable()
        result = self.run_search(
            self.journal(Limits(calls=3, model_tokens=RESERVED_TOKENS)),
            lambda source, *_: Page(records=(shared(source),), next_cursor="more"),
            Unavailable(),
        )
        self.assertTrue(result.plans[0].fallback)
        self.assertEqual(result.model_calls, 1)
        self.assertEqual(result.provider_calls, 3)
        self.assertEqual(result.status, "partial")

    def test_restart_reuses_committed_page_and_reserves_a_new_interrupted_attempt(self):
        journal = self.journal(Limits(calls=5))
        query = Query(terms="edge latency", facet="metric")
        first = operation("search", "openalex", query.terms, None)
        self.assertTrue(journal.reserve(first, 1, "provider", source="openalex"))
        event = SearchAttempt(source="openalex", query=query,
                              retrieved_at=datetime.fromtimestamp(self.clock(), UTC),
                              status="success", page=Page(records=(shared("openalex"),)), attempt=1)
        journal.settle(first, 1, event.model_dump_json())
        with self.assertRaisesRegex(ValueError, "already settled"):
            journal.settle(first, 1, event.model_dump_json())
        key = operation("search", "semantic_scholar", query.terms, None)
        self.assertTrue(journal.reserve(key, 1, "provider", source="semantic_scholar"))
        reopened = Journal(JobRepository(self.path), journal.ids, journal.request, self.clock)
        result = self.run_search(reopened, lambda source, *_: Page(records=(shared(source),)))
        self.assertNotIn(("openalex", query.terms, None), self.calls)
        self.assertEqual(result.unresolved_calls, 1)
        self.assertEqual(len(result.selected), 1)
        self.assertEqual(len(reopened.attempts(key)), 2)

    def test_worker_clarifies_through_api_and_delivers_durable_result(self):
        worker = DiscoveryWorker(self.repository, self.adapters(lambda source, *_: Page(records=(shared(source),))),
                                 TestRanker(), ScriptedPlanner(clarify=True), limits=Limits(calls=3))
        with TestClient(create_app(self.path)) as client:
            response = client.post("/research/jobs", json={"idea": "edge latency"})
            self.assertEqual(response.status_code, 202)
            location = response.headers["Location"]
            worker.run_next()
            paused = client.get(location).json()
            self.assertEqual(paused["status"], "awaiting_clarification")
            self.assertEqual(self.calls, [])
            self.assertEqual(paused["discovery"]["question"], "Which device?")
            self.assertFalse(worker.run_next())
            endpoint = location + "/clarification"
            self.assertEqual(client.post(endpoint, json={"answer": "Raspberry Pi"}).status_code, 202)
            self.assertEqual(client.post(endpoint, json={"answer": "Again"}).status_code, 409)
            worker.run_next()
            observed = client.get(location).json()
            self.assertEqual((observed["status"], observed["selected_studies"]), ("completed", 1))
            self.assertEqual((observed["provider_calls"], observed["committed_search_pages"]), (3, 3))
            self.assertEqual(set(observed["discovery"]["coverage"]), set(SOURCES))
            self.assertFalse(worker.run_next())
            self.assertEqual(client.get(location).json(), observed)

from datetime import date, datetime, UTC
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx
from fastapi.testclient import TestClient

from research_gap.discovery.contracts import (
    DiscoveryRequest, DiscoveryResult, Limits, Page, Proposal, Query, Record, SearchAttempt, SOURCES,
)
from research_gap.discovery.planner import (
    ModelReply, ModelUnavailable, OmniRoute, RESERVED_TOKENS, keyword_terms, validate_proposal,
)
from research_gap.discovery.providers import SearchError
from research_gap.discovery.repository import Journal
from research_gap.discovery.workflow import Discovery, operation
from research_gap.jobs.api import create_app
from research_gap.jobs.contracts import JobIds, SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.jobs.worker import DiscoveryWorker

from .test_omniroute import reply as omniroute_reply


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
        self.contexts = []

    def propose(self, context, timeout, *, attempt=1):
        self.contexts.append(context)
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
        planner = ScriptedPlanner()
        result = self.run_search(self.journal(), lambda source, *_: Page(records=(shared(source),)), planner)
        self.assertEqual(result.status, "complete")
        self.assertEqual([plan.queries[0].terms for plan in result.plans], ["edge latency", "device delay"])
        self.assertEqual(result.plans[1].parent, 0)
        self.assertEqual(result.provider_calls, 6)
        self.assertEqual(result.model_tokens, 16)
        self.assertEqual([call[0] for call in self.calls[:3]], list(SOURCES))
        self.assertEqual(len(result.selected), 1)
        self.assertEqual(len(result.selected[0].versions), 3)
        self.assertTrue(all(search.filters == {"date_from": "2024-01-01"} for search in result.searches))
        self.assertNotIn("search_summary", planner.contexts[0])
        self.assertEqual(planner.contexts[1]["used_search_terms"], ["edge latency"])
        self.assertEqual(planner.contexts[1]["search_summary"], {
            "unique_studies": 1, "successful_pages": 3, "providers_with_errors": [],
        })

    def test_planner_discards_provider_syntax_and_keeps_provider_neutral_terms(self):
        proposal = Proposal(objective="Compare runtimes", queries=(
            Query(terms="all:latency AND all:tinyml", facet="metric"),
            Query(terms="title:benchmark", facet="method"),
            Query(terms="Raspberry Pi TinyML inference latency", facet="device"),
        ))
        valid = validate_proposal(proposal, set())
        self.assertEqual([query.terms for query in valid.queries], ["Raspberry Pi TinyML inference latency"])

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

    def test_missing_core_key_keeps_other_providers_and_old_results_readable(self):
        def respond(source, *_):
            if source == "core":
                raise SearchError("missing_api_key")
            return Page(records=(shared(source),))

        result = self.run_search(self.journal(), respond)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.coverage["core"].reasons, ("missing_api_key", "credential_error"))
        self.assertEqual(sum(source == "core" for source, *_ in self.calls), 1)
        self.assertEqual(len(result.selected), 1)
        self.assertEqual({version.source for version in result.selected[0].versions}, {"openalex", "arxiv"})
        legacy = DiscoveryResult.model_validate_json(result.model_dump_json().replace('"core"', '"semantic_scholar"'))
        self.assertIn("semantic_scholar", legacy.coverage)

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
            def propose(self, context, timeout, *, attempt=1):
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

    def test_fallback_keeps_the_topic_together_for_every_provider(self):
        idea = "I want to build an AI system that detects fake news on social media"
        ids = self.repository.submit(SubmitResearch(idea=idea))
        self.repository.claim()
        request = DiscoveryRequest(session=self.repository.session(ids), job_id=ids.job_id)
        journal = Journal(self.repository, ids, request, self.clock)
        discovery = Discovery(journal, self.adapters(lambda *_: Page()), TestRanker(), wait=self.clock.wait)
        result = discovery.run()

        self.assertTrue(result.plans[0].fallback)
        terms = result.plans[0].queries[0].terms
        self.assertEqual(terms, "fake news detection social media")
        self.assertEqual(self.calls, [(source, terms, None) for source in SOURCES])

    def test_fallback_removes_request_filler_but_preserves_comparisons_and_negation(self):
        self.assertEqual(
            keyword_terms("Please find research papers on machine learning versus deep learning without labels"),
            "machine learning versus deep learning without labels",
        )
        self.assertEqual(
            keyword_terms("Which studies classify fake news using graph neural networks"),
            "fake news classification using graph neural networks",
        )

    def test_omniroute_switches_allowed_models_within_the_model_retry_budget(self):
        called = []
        models = ("chatgpt/gpt-6-luna", "chatgpt/gpt-6.1-sol")

        def respond(request):
            model = json.loads(request.content)["model"]
            called.append(model)
            return httpx.Response(429) if model == models[0] else omniroute_reply(model)

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(respond)))
        planner = OmniRoute(client, "mock-token", models)
        journal = self.journal(Limits(calls=3))
        result = self.run_search(journal, lambda source, *_: Page(records=(shared(source),)), planner)
        self.assertEqual(called, list(models))
        self.assertEqual(result.model_calls, 2)
        self.assertEqual(result.plans[0].served_model, models[1])
        self.assertFalse(result.plans[0].fallback)

    def test_omniroute_mismatch_disables_further_model_dispatch_even_after_replay(self):
        calls = []

        def respond(request):
            calls.append(request)
            return omniroute_reply("gpt-6.2-sol")

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(respond)))
        planner = OmniRoute(client, "mock-token", ("chatgpt/gpt-6-luna", "chatgpt/gpt-6.1-sol"))
        journal = self.journal()
        for _ in range(2):
            result = self.run_search(journal, lambda source, *_: Page(records=(shared(source),)), planner)
            self.assertEqual(result.model_calls, 1)
            self.assertEqual(len(result.plans), 1)
            self.assertTrue(result.plans[0].fallback)
            self.assertIn("unexpected_model", result.plans[0].reason)
        self.assertEqual(len(calls), 1)

    def test_oversized_fallback_is_reported_without_a_truncated_search(self):
        idea = " ".join(f"term{number:03d}" for number in range(40)) + " fake news"
        ids = self.repository.submit(SubmitResearch(idea=idea))
        self.repository.claim()
        request = DiscoveryRequest(session=self.repository.session(ids), job_id=ids.job_id)
        journal = Journal(self.repository, ids, request, self.clock)
        discovery = Discovery(journal, self.adapters(lambda *_: Page()), TestRanker(), wait=self.clock.wait)
        result = discovery.run()
        self.assertEqual(result.stop_reason, "keyword_query_too_long")
        self.assertEqual(self.calls, [])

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
        key = operation("search", "core", query.terms, None)
        self.assertTrue(journal.reserve(key, 1, "provider", source="core"))
        reopened = Journal(JobRepository(self.path), journal.ids, journal.request, self.clock)
        result = self.run_search(reopened, lambda source, *_: Page(records=(shared(source),)))
        self.assertNotIn(("openalex", query.terms, None), self.calls)
        self.assertEqual(result.unresolved_calls, 1)
        self.assertEqual(len(result.selected), 1)
        self.assertEqual(len(reopened.attempts(key)), 2)

    def test_shortlisted_arxiv_ids_gain_their_arxiv_record_in_one_replayable_lookup(self):
        lookups = []

        class LookupArxiv(FrozenProvider):
            def lookup(self, identifiers, timeout):
                lookups.append(identifiers)
                return Page(records=(
                    Record(source="arxiv", work_id="2305.14094v2", arxiv_id="2305.14094v2",
                           title="edge latency preprint", published="2023-05-01"),
                    # A conflicting DOI keeps the record out of the study (RD-05), and an unrequested
                    # record is ignored.
                    Record(source="arxiv", work_id="2306.00001v1", arxiv_id="2306.00001v1", doi="10.1234/elsewhere",
                           title="edge latency other preprint", published="2023-06-01"),
                    Record(source="arxiv", work_id="2399.00001v1", arxiv_id="2399.00001v1", title="edge latency"),
                ))

        def respond(source, *_):
            if source != "openalex":
                return Page()
            return Page(records=(
                Record(source="openalex", work_id="W1", doi="10.1234/one", arxiv_id="https://arxiv.org/abs/2305.14094",
                       title="edge latency study", published="2024-02-01"),
                Record(source="openalex", work_id="W2", doi="10.1234/two", arxiv_id="2306.00001",
                       title="edge latency other", published="2024-03-01"),
            ))

        journal = self.journal()
        adapters = tuple(LookupArxiv(source, respond, self.calls) if source == "arxiv"
                         else FrozenProvider(source, respond, self.calls) for source in SOURCES)
        result = Discovery(journal, adapters, TestRanker(), ScriptedPlanner(), self.clock.wait).run()
        self.assertEqual(lookups, [("2305.14094", "2306.00001")])
        versions = {study.scored_version_id: [item.version_id for item in study.versions] for study in result.selected}
        self.assertEqual(versions, {"openalex:W1": ["arxiv:2305.14094v2", "openalex:W1"], "openalex:W2": ["openalex:W2"]})
        self.assertIn(("arxiv:2306.00001v1", "openalex:W2"), result.ambiguous_matches)
        lookup = result.searches[-1]
        self.assertEqual((lookup.source, lookup.status, lookup.cursor), ("arxiv", "success", "2305.14094,2306.00001"))
        self.assertEqual(result.provider_calls, 7)   # 2 plans x 3 sources + 1 lookup
        # Replay reads the journaled lookup instead of calling arXiv again.
        before = tuple(study.model_copy(update={"versions": tuple(v for v in study.versions if v.source != "arxiv")})
                       for study in result.selected)
        replay = Discovery(journal, adapters, TestRanker(), ScriptedPlanner(), self.clock.wait).preprints(
            {"selected": before, "searches": result.searches[:-1]})
        self.assertEqual(len(lookups), 1)
        self.assertEqual(replay["selected"], result.selected)

    def test_a_timed_out_arxiv_lookup_is_retried_once(self):
        outcomes = [SearchError("timeout", True), Page(records=(
            Record(source="arxiv", work_id="2305.14094v2", arxiv_id="2305.14094v2", title="edge latency preprint"),))]

        class FlakyArxiv(FrozenProvider):
            def lookup(self, identifiers, timeout):
                self.calls.append(("lookup", timeout))
                outcome = outcomes.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

        def respond(source, *_):
            return Page(records=(Record(source="openalex", work_id="W1", arxiv_id="2305.14094",
                                        title="edge latency study", published="2024-02-01"),)) \
                if source == "openalex" else Page()

        adapters = tuple(FlakyArxiv(source, respond, self.calls) if source == "arxiv"
                         else FrozenProvider(source, respond, self.calls) for source in SOURCES)
        result = Discovery(self.journal(), adapters, TestRanker(), ScriptedPlanner(), self.clock.wait).run()
        lookups = [item for item in result.searches if item.query.terms == "arxiv id lookup"]
        self.assertEqual([(item.status, item.attempt) for item in lookups], [("error", 1), ("success", 2)])
        self.assertTrue(all(call[1] <= 20 for call in self.calls if call[0] == "lookup"))
        self.assertEqual([item.version_id for item in result.selected[0].versions],
                         ["arxiv:2305.14094v2", "openalex:W1"])

    def test_an_arxiv_retry_after_is_honoured_only_within_the_budget(self):
        """Live run 7: arXiv answered HTTP 429; the retry must wait as asked, or stop if that exceeds the budget.
        Live run 10: a 429 without Retry-After was retried 0.7 s later and refused again; it now waits
        the fixed backoff first."""
        from research_gap.discovery.workflow import ARXIV_BACKOFF

        for reason, delay, expected, waited in (
                ("http_429", 5, [("error", 1), ("success", 2)], 5),
                ("http_429", 10_000, [("error", 1)], 0),
                ("rate_limited", 0, [("error", 1), ("success", 2)], ARXIV_BACKOFF)):
            with self.subTest(reason=reason, delay=delay):
                self.setUp()
                waits = []
                outcomes = [SearchError(reason, True, delay), Page(records=(
                    Record(source="arxiv", work_id="2305.14094v2", arxiv_id="2305.14094v2", title="preprint"),))]

                class LimitedArxiv(FrozenProvider):
                    def lookup(self, identifiers, timeout):
                        outcome = outcomes.pop(0)
                        if isinstance(outcome, Exception):
                            raise outcome
                        return outcome

                def respond(source, *_):
                    return Page(records=(Record(source="openalex", work_id="W1", arxiv_id="2305.14094",
                                                title="edge latency study", published="2024-02-01"),))                         if source == "openalex" else Page()

                adapters = tuple(LimitedArxiv(source, respond, self.calls) if source == "arxiv"
                                 else FrozenProvider(source, respond, self.calls) for source in SOURCES)
                class LookupClock:
                    """Records waits made between the two lookup attempts."""
                    def __init__(self, clock):
                        self.clock = clock

                    def __call__(self, seconds):
                        if outcomes and isinstance(outcomes[0], Page):
                            waits.append(seconds)
                        self.clock.wait(seconds)

                start = self.clock.now
                result = Discovery(self.journal(), adapters, TestRanker(), ScriptedPlanner(),
                                   LookupClock(self.clock)).run()
                lookups = [item for item in result.searches if item.query.terms == "arxiv id lookup"]
                self.assertEqual([(item.status, item.attempt) for item in lookups], expected)
                self.assertLess(self.clock.now - start, 10_000)
                self.assertEqual(max(waits, default=0), waited)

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

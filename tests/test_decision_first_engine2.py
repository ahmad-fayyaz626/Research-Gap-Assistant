"""Decision-first Engine 2 changes (DF-01 to DF-04): sentence-reference screening, the ranked
subset, bounded concurrent dispatch and selective full-text acquisition."""

import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pymupdf

from research_gap.acquisition.contracts import AcquisitionConfig
from research_gap.acquisition.fetcher import PdfFetcher
from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.acquisition.service import AcquisitionService
from research_gap.discovery.contracts import DiscoveryResult
from research_gap.discovery.planner import OmniRoute
from research_gap.acquisition.indexing import index_during_acquisition
from research_gap.gaps.runner import needs_indexing
from research_gap.jobs.worker import WorkerBusy, worker_slot
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.understanding import strategy_model
from research_gap.understanding.field_profiles import WireSizeBound, field_settings, load_paper_handoff
from research_gap.understanding.preliminary import (
    _interpret_sentences, abstract_sentences, load_preliminary_profiles, ranked_subset, resolve_abstract_span,
    run_preliminary_profiles)
from research_gap.understanding.strategy_contracts import InferenceReply
from research_gap.understanding.strategy_model import OmniRouteExtraction
from test_acquisition import candidate, ranked

ABSTRACT = ("Edge devices need fast inference. We propose an early-exit network for phones. "
            "It was tested on CIFAR-10. Latency fell by 31% versus the full model. "
            "Energy was not measured.")


def usage(prompt=40, completion=20):
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}


class SentenceTests(unittest.TestCase):
    def test_sentence_offsets_are_exact_and_trimmed(self):
        text = "  First claim holds.  Second one (n=3) too! 3 more?\n\"Quoted\" end."
        spans = abstract_sentences(text)
        self.assertEqual([text[a:b] for a, b in spans],
                         ["First claim holds.", "Second one (n=3) too!", "3 more?", "\"Quoted\" end."])
        self.assertEqual(abstract_sentences("No terminal punctuation"), ((0, 23),))
        # Decimal points and lowercase continuations do not split.
        self.assertEqual(len(abstract_sentences("Accuracy was 0.93. e.g. it rose.")), 1)

    def test_references_become_exact_contiguous_spans(self):
        record = candidate("paper", abstract=ABSTRACT)

        def row(observations, principal=None):
            return json.dumps({"papers": [{"study_id": "paper", "observations": observations,
                                           "principal_result": principal}]})

        result = _interpret_sentences(row([
            {"field": "methods", "value": "Early-exit network", "sentences": ["S2"]},
            {"field": "findings", "value": "Latency fell 31%", "sentences": ["S2", "S4"]},
            {"field": "datasets", "value": "CIFAR-10", "sentences": ["S9"]},
            {"field": "problem", "value": "Fast inference", "sentences": ["S1", "S5"]},
            {"field": "limitations", "value": "Energy rose 12%", "sentences": ["S5"]},
            {"field": "metrics", "value": "Latency", "sentences": ["4"]},
        ], {"value": "Latency fell", "comparator": "full model", "metric": "latency", "magnitude": "31%",
            "sentences": ["S4"]}), [("paper", record)])["paper"]
        methods = result.fields["methods"].evidence
        self.assertEqual(methods.quote, "We propose an early-exit network for phones.")
        self.assertEqual(ABSTRACT[methods.start:methods.end], methods.quote)
        findings = result.fields["findings"].evidence
        self.assertEqual(findings.quote, ABSTRACT[ABSTRACT.index("We propose"):ABSTRACT.index(" Energy")])
        for name, reason in (("datasets", "invalid_sentence_reference"), ("problem", "invalid_sentence_reference"),
                             ("limitations", "number_not_in_quote"), ("metrics", "invalid_sentence_reference")):
            with self.subTest(field=name):
                self.assertIsNone(result.fields[name])
                self.assertEqual(result.field_evidence[name].reason, reason)
        self.assertEqual(result.principal_result.status, "stated")
        self.assertEqual(result.principal_result.quote, "Latency fell by 31% versus the full model.")
        self.assertEqual(result.principal_evidence.quote, result.principal_result.quote)

    def test_an_absence_statement_is_withheld_not_stated(self):
        """Live run 6: "The abstract states no explicit limitations" became a stated limitation."""
        record = candidate("paper", abstract=ABSTRACT)
        observations = [
            {"field": "limitations", "value": "The abstract states no explicit limitations.", "sentences": ["S5"]},
            {"field": "datasets", "value": "Not mentioned", "sentences": ["S3"]},
            {"field": "methods", "value": "None", "sentences": ["S2"]},
            # A real negative finding stated by the abstract is kept.
            {"field": "findings", "value": "Energy was not measured", "sentences": ["S5"]},
        ]
        result = _interpret_sentences(json.dumps({"papers": [{"study_id": "paper", "observations": observations,
                                                              "principal_result": None}]}),
                                      [("paper", record)])["paper"]
        for name in ("limitations", "datasets", "methods"):
            with self.subTest(field=name):
                self.assertIsNone(result.fields[name])
                self.assertEqual(result.field_evidence[name].reason, "absence_statement")
        self.assertEqual(result.fields["findings"].evidence.quote, "Energy was not measured.")

    def test_batch_identity_and_repeated_fields_are_rejected(self):
        record = candidate("paper", abstract=ABSTRACT)
        valid = {"study_id": "paper", "observations": [], "principal_result": None}
        repeated = {**valid, "observations": [{"field": "methods", "value": "A", "sentences": ["S2"]}] * 2}
        for rows in ([], [valid, valid], [{**valid, "study_id": "foreign"}], [repeated]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                _interpret_sentences(json.dumps({"papers": rows}), [("paper", record)])


class ScreeningSubsetTests(unittest.TestCase):
    def test_slots_skip_abstractless_studies_and_likely_duplicates_without_merging(self):
        from research_gap.discovery.contracts import Record

        def study(sid, rank, title, authors, abstract="An abstract.", **extra):
            return ranked(sid, Record(source="core", work_id=sid, title=title, abstract=abstract,
                                      authors=authors, **extra), rank=rank)

        selected = (
            study("none", 1, "Early exit study", ("Ann Lee",), abstract=None),
            study("core", 2, "Edge AI with Early Exit", ("Mao, Yuyi", "Dong, Rongkang")),
            study("arxiv", 3, "Edge AI with early-exit", ("Rongkang Dong", "Yuyi Mao"), arxiv_id="2206.07269"),
            study("other-team", 4, "Edge AI with Early Exit", ("Ann Lee", "Yuyi Mao")),
            study("untitled", 5, "", ("Mao, Yuyi", "Dong, Rongkang")),
            study("next", 6, "Another paper", ()),
        )
        discovery = DiscoveryResult(
            session_id="s", job_id="j", idea="x", selected=selected, status="complete", coverage={}, shortfall=0,
            stop_reason="test_fixture", model="fixture", ranker="fixture", provider_calls=0, model_calls=0,
            model_tokens=0, unresolved_calls=0, elapsed_seconds=0)
        # No abstract: skipped. Same title and surnames: one slot. A different author set or no title: kept.
        self.assertEqual([s.id for s in ranked_subset(discovery, 4)], ["core", "other-team", "untitled", "next"])
        self.assertEqual(len(discovery.selected), 6)


class ScreeningRunTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.directory / "jobs.sqlite")
        self.jobs.initialize()
        self.ids = self.jobs.submit(SubmitResearch(idea="early exit inference"))
        self.repo = AcquisitionRepository(self.jobs, self.ids)

    def discovery(self, count):
        # Shortlist order differs from rank order so the subset must follow rank.
        studies = tuple(ranked(f"s{i}", candidate(f"p{i}", abstract=f"Study {i} used method {i}. It worked."),
                               rank=count - i) for i in range(count))
        return DiscoveryResult(
            **self.ids.model_dump(), idea="early exit inference", selected=studies, status="complete",
            coverage={}, shortfall=0, stop_reason="test_fixture", model="fixture", ranker="fixture",
            provider_calls=0, model_calls=0, model_tokens=0, unresolved_calls=0, elapsed_seconds=0)

    def completed(self, discovery):
        return patch.object(self.jobs, "view", return_value=SimpleNamespace(status="completed", discovery=discovery))

    def test_dashboard_screening_accepts_observed_usage_but_enforces_reservation(self):
        from research_gap.understanding.preliminary import dashboard_screen_settings

        original = field_settings()
        settings = dashboard_screen_settings(original)
        self.assertEqual(settings.job_tokens, original.job_tokens)
        self.assertEqual(original.output_tokens, 1500)
        self.assertEqual(dashboard_screen_settings(field_settings(output_tokens=900)).output_tokens, 900)
        sent = []

        class Model:
            route = settings.model
            identity = "screening-usage-test"
            burst = 1

            def input_size(self, payload):
                return 3000

            def complete(self, payload, timeout):
                papers = json.loads(payload["messages"][1]["content"])["papers"]
                sent.append(payload["max_completion_tokens"])
                return InferenceReply(served_model=self.route, input_tokens=1500,
                    output_tokens=1687 if len(sent) == 1 else 2049,
                    content=json.dumps({"papers": [{"study_id": p["study_id"], "principal_result": None,
                        "observations": [{"field": "methods", "value": "Method used", "sentences": ["S1"]}]}
                        for p in papers]}))

        with self.completed(self.discovery(10)):
            def run():
                return run_preliminary_profiles(self.repo, Model(), settings, sentence_references=True, limit=10)
            result = run()
            self.assertEqual(sum(p.status == "screened" for p in result.papers), 5)
            self.assertEqual(sum(p.reason == "oversized_response" for p in result.papers), 5)
            self.assertEqual(run().papers, result.papers)
            self.assertEqual(sent, [2016, 2016])

    def test_ranked_subset_concurrent_batches_and_replay(self):
        discovery = self.discovery(9)
        settings = field_settings(output_tokens=4000)
        barrier = threading.Barrier(2, timeout=10)
        sent = []

        class Model:
            route = settings.model
            identity = "sentence-fixture"
            burst = 2

            def input_size(self, payload):
                return 2000

            def complete(self, payload, timeout):
                batch = json.loads(payload["messages"][1]["content"])["papers"]
                sent.append(sorted(p["study_id"] for p in batch))
                barrier.wait()  # Fails unless both batches are in flight together.
                return InferenceReply(served_model=self.route, input_tokens=100, output_tokens=200,
                                      content=json.dumps({"papers": [{
                                          "study_id": p["study_id"], "principal_result": None,
                                          "observations": [{"field": "methods", "value": "Method used",
                                                            "sentences": ["S1"]}]} for p in batch]}))

        self.assertEqual([s.id for s in ranked_subset(discovery, 7)], [f"s{i}" for i in range(2, 9)])
        with self.completed(discovery):
            run = run_preliminary_profiles(self.repo, Model(), settings, sentence_references=True, limit=7, balance=True)
            self.assertEqual(sorted(sum(sent, [])), [f"s{i}" for i in range(2, 9)])
            self.assertEqual(sorted(map(len, sent)), [3, 4])
            self.assertEqual(run.unscreened_study_ids, ("s0", "s1"))
            self.assertEqual([p.study_id for p in run.papers], [f"s{i}" for i in range(2, 9)])
            self.assertTrue(all(p.status == "screened" for p in run.papers))
            evidence = run.papers[0].fields["methods"].evidence
            self.assertEqual(evidence.quote, "Study 2 used method 2.")
            self.assertTrue(resolve_abstract_span(self.repo, "s2", evidence))
            self.assertEqual(run.usage.calls, 2)
            # Replay makes no call, with or without the flag, and the loader reads screening_v3.
            self.assertEqual(run_preliminary_profiles(self.repo, Model(), settings), run)
            self.assertEqual(load_preliminary_profiles(self.repo), run)
            self.assertEqual(len(sent), 2)
            handoff = {p.study_id: p for p in load_paper_handoff(self.repo, index_config_key="k").papers}
            self.assertEqual(handoff["s0"].screening_status, "not_run")
            self.assertEqual(handoff["s5"].screening_status, "screened")

    def test_existing_quote_copy_run_keeps_replaying(self):
        discovery = self.discovery(2)
        settings = field_settings()
        calls = []

        class Model:
            route = settings.model
            identity = "v2-fixture"

            def input_size(self, payload):
                return 1000

            def complete(self, payload, timeout):
                batch = json.loads(payload["messages"][1]["content"])["papers"]
                calls.append(batch)
                return InferenceReply(served_model=self.route, input_tokens=10, output_tokens=10, content=json.dumps(
                    {"papers": [{"study_id": p["study_id"], "title": p["title"], "principal_result": None,
                                 "observations": []} for p in batch]}))

        with self.completed(discovery):
            first = run_preliminary_profiles(self.repo, Model(), settings)
            self.assertIn("abstract", calls[0][0])
            again = run_preliminary_profiles(self.repo, Model(), settings, sentence_references=True, limit=1)
            self.assertEqual(again, first)
            self.assertEqual(again.unscreened_study_ids, ())
            self.assertEqual(len(calls), 1)

    def test_fresh_concurrent_reservations_are_not_crash_history(self):
        settings = field_settings()
        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(429, json={"error": "quota"})), trust_env=False))
        model = OmniRouteExtraction(OmniRoute(client, "fixture", (settings.model,)), settings, WireSizeBound(),
                                    qualified=True, burst=3)
        barrier = threading.Barrier(3, timeout=5)
        complete = model.complete
        def together(*args, **kwargs):
            barrier.wait()
            return complete(*args, **kwargs)
        with self.completed(self.discovery(15)), patch.object(model, "complete", together), \
                patch.object(strategy_model, "sleep", side_effect=AssertionError("false legacy dispatch")):
            run_preliminary_profiles(self.repo, model, settings, sentence_references=True, limit=15)
        with self.jobs.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM engine2_strategy_plans WHERE operation LIKE 'rate-legacy:%'").fetchone()[0], 0)

    def test_quota_error_stops_concurrent_screening(self):
        discovery = self.discovery(10)
        settings = field_settings(output_tokens=4000)
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(429, json={"error": "quota"})

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(respond), trust_env=False))
        model = OmniRouteExtraction(OmniRoute(client, "fixture", (settings.model,)), settings, WireSizeBound(),
                                    qualified=True, burst=2)
        with self.completed(discovery):
            run = run_preliminary_profiles(self.repo, model, settings, sentence_references=True, limit=10)
        # The second batch may be in flight before the first error returns, but never more than burst.
        self.assertIn(len(requests), (1, 2))
        self.assertEqual({p.reason for p in run.papers}, {"provider_quota_or_rate_limit"})
        self.assertEqual(model.stop_reason, "provider_quota_or_rate_limit")
        before = len(requests)
        self.assertEqual(model.complete({"messages": []}, 10), InferenceReply(error="provider_quota_or_rate_limit"))
        self.assertEqual(len(requests), before)


class PacingTests(unittest.TestCase):
    def dispatch_times(self, burst, calls):
        clock = [1000.0]
        times = []

        def respond(request):
            times.append(clock[0])
            return httpx.Response(200, json={"model": "gpt-6-luna", "usage": usage(), "choices": [
                {"finish_reason": "stop", "message": {"content": "{}"}}]})

        def sleep(seconds):
            clock[0] += seconds

        settings = field_settings()
        client = httpx.Client(transport=httpx.MockTransport(respond), trust_env=False)
        self.addCleanup(client.close)
        model = OmniRouteExtraction(OmniRoute(client, "fixture", (settings.model,)), settings, WireSizeBound(),
                                    qualified=True, burst=burst)
        with patch.object(strategy_model, "monotonic", lambda: clock[0]), patch.object(strategy_model, "sleep", sleep):
            for _ in range(calls):
                self.assertIsNone(model.complete({"messages": []}, 600, ceiling=600).error)
        return [round(t - 1000.0, 2) for t in times]

    def test_burst_dispatches_together_within_six_per_window(self):
        times = self.dispatch_times(5, 13)
        self.assertEqual(times[:5], [0.0] * 5)
        self.assertAlmostEqual(times[5], 5 * 62 / 6, places=1)
        for index, start in enumerate(times):
            self.assertLessEqual(sum(start <= other < start + 62 for other in times[index:]), 6)
        with self.assertRaises(ValueError):
            OmniRouteExtraction(SimpleNamespace(models=("chatgpt/gpt-6-luna",)), field_settings(), WireSizeBound(),
                                burst=6)

    def test_default_burst_keeps_existing_spacing(self):
        times = self.dispatch_times(1, 4)
        self.assertEqual(times, [round(i * 62 / 6, 2) for i in range(4)])


class SelectiveAcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.directory / "jobs.sqlite")
        self.jobs.initialize()
        self.ids = self.jobs.submit(SubmitResearch(idea="edge inference"))
        self.repo = AcquisitionRepository(self.jobs, self.ids)
        config = AcquisitionConfig(storage_root=self.directory / "sources", per_host_interval=0)
        self.requests = []

        def response(request):
            self.requests.append(request.url.path)
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((36, 62), "Fixture: the method reduced latency.")
                data = pdf.tobytes()
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

        self.acquisition = AcquisitionService(self.repo, config, PdfFetcher(
            config, transport=httpx.MockTransport(response), resolver=lambda *_: ("8.8.8.8",)))
        studies = (
            ranked("nopdf", candidate("nopdf", abstract="No open copy exists.")),
            ranked("first", candidate("first", abstract="First abstract.", url="https://papers.test/first.pdf")),
            ranked("second", candidate("second", abstract="Second abstract.", url="https://papers.test/second.pdf")),
            ranked("other", candidate("other", abstract="Other abstract.", url="https://papers.test/other.pdf")),
        )
        self.discovery = DiscoveryResult(
            **self.ids.model_dump(), idea="edge inference", selected=studies, status="complete", coverage={},
            shortfall=0, stop_reason="test_fixture", model="fixture", ranker="fixture", provider_calls=0,
            model_calls=0, model_tokens=0, unresolved_calls=0, elapsed_seconds=0)

    def test_warmup_skipped_only_for_a_complete_current_index(self):
        index = unittest.mock.Mock()
        self.assertTrue(needs_indexing(self.discovery, self.repo, index))
        self.acquisition.run(self.discovery, seconds=60, full_text_studies=(), full_text_target=0)
        index.status.return_value = None
        self.assertTrue(needs_indexing(self.discovery, self.repo, index))
        index.status.return_value = SimpleNamespace(status="failed")
        self.assertTrue(needs_indexing(self.discovery, self.repo, index))
        index.status.return_value = SimpleNamespace(status="indexed")
        self.assertFalse(needs_indexing(self.discovery, self.repo, index))

    def test_index_overlaps_acquisition_under_one_lock(self):
        started, acquiring = threading.Event(), threading.Event()
        warm = unittest.mock.Mock()
        statuses, drain = [], []
        acquire = self.acquisition._acquire

        def process(item):
            warm.join.assert_called()
            self.assertEqual(self.repo.get(item.study_id), item)
            if item.study_id == "nopdf":
                started.set()
                self.assertTrue(acquiring.wait(5))
            with self.assertRaises(WorkerBusy):
                with worker_slot(self.jobs.path):
                    self.fail("worker lock released early")
            return item.study_id

        def fetch(study, deadline):
            if study.id == "first":
                self.assertTrue(started.wait(5))
                acquiring.set()
            return acquire(study, deadline)

        with patch.object(self.acquisition, "_acquire", fetch):
            batch = self.acquisition.run(
                self.discovery, seconds=60, full_text_studies=("nopdf", "first"), full_text_target=1,
                consumer=index_during_acquisition(SimpleNamespace(index=process), warm, statuses, drain.append))
        self.assertEqual(statuses, [item.study_id for item in batch.outcomes])
        self.assertEqual(len(drain), 1)

    def test_index_exception_releases_lock_and_replay_reuses_documents(self):
        index = unittest.mock.Mock()
        index.index.side_effect = RuntimeError("index offline")
        with self.assertRaisesRegex(RuntimeError, "index offline"):
            self.acquisition.run(self.discovery, seconds=60, full_text_studies=("first",), full_text_target=1,
                                 consumer=index_during_acquisition(index, None, [], lambda _: None))
        statuses = []
        index.index.side_effect = lambda item: item.study_id
        batch = self.acquisition.run(self.discovery, seconds=60, full_text_studies=("first",), full_text_target=1,
                                     consumer=index_during_acquisition(index, None, statuses, lambda _: None))
        self.assertEqual(statuses, [item.study_id for item in batch.outcomes])
        self.assertEqual(self.requests, ["/first.pdf"])
        self.assertEqual(batch.attempted_studies, 4)

    def test_parallel_transfers_stop_at_target_and_replay_in_order(self):
        self.acquisition.parallel_downloads = True
        gate = threading.Barrier(2)
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((36, 62), "Fixture: the method reduced latency.")
            data = pdf.tobytes()

        def response(request):
            self.requests.append(request.url.path)
            if request.url.path in ("/first.pdf", "/second.pdf"):
                gate.wait(timeout=10)
            if request.url.path == "/first.pdf":
                return httpx.Response(403)
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

        self.acquisition.fetcher.transport = httpx.MockTransport(response)
        def run():
            return self.acquisition.run(self.discovery, seconds=60,
                                        full_text_studies=("first", "second", "other"), full_text_target=2)
        batch = run()
        self.assertEqual([o.study_id for o in batch.outcomes], ["first", "second", "other", "nopdf"])
        self.assertEqual(batch.outcomes[0].failure_reason, "http_403")
        self.assertEqual(sum(o.document.availability == "full_text" for o in batch.outcomes), 2)
        self.assertEqual(run().outcomes, batch.outcomes)
        self.assertCountEqual(self.requests, ["/first.pdf", "/second.pdf", "/other.pdf"])

    def test_full_text_only_until_target_and_replay(self):
        run = lambda: self.acquisition.run(self.discovery, seconds=60,  # noqa: E731
                                           full_text_studies=("nopdf", "first", "second"), full_text_target=1)
        batch = run()
        reasons = {o.study_id: (o.document.availability, o.failure_reason) for o in batch.outcomes}
        self.assertEqual(reasons, {
            "nopdf": ("abstract_only", "no_open_pdf"),
            "first": ("full_text", None),
            "second": ("abstract_only", "full_text_not_requested"),
            "other": ("abstract_only", "full_text_not_requested"),
        })
        self.assertEqual(self.requests, ["/first.pdf"])
        self.assertEqual(batch.attempted_studies, 4)
        self.assertEqual(run().outcomes, batch.outcomes)
        self.assertEqual(self.requests, ["/first.pdf"])

    def test_default_run_is_unchanged_and_bad_arguments_fail(self):
        with self.assertRaises(ValueError):
            self.acquisition.run(self.discovery, seconds=60, full_text_studies=("missing",), full_text_target=1)
        with self.assertRaises(ValueError):
            self.acquisition.run(self.discovery, seconds=60, full_text_studies=("first",))
        batch = self.acquisition.run(self.discovery, seconds=60)
        self.assertEqual(sum(o.document.availability == "full_text" for o in batch.outcomes), 3)
        self.assertEqual(sorted(self.requests), ["/first.pdf", "/other.pdf", "/second.pdf"])


if __name__ == "__main__":
    unittest.main()

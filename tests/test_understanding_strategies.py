"""Exercise Engine 2 strategies and the shared gateway entirely offline."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.discovery.planner import OmniRoute
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.contracts import ChunkConfig
from research_gap.rag.hybrid import HybridPolicy
from research_gap.rag.store import PassageIndex
from research_gap.understanding.contracts import FIELDS
from research_gap.understanding.strategy_contracts import BatchClaims, InferenceReply, StrategySettings
from research_gap.understanding.strategy_engine import StrategyAnalyst
from research_gap.understanding.strategy_evaluation import ClaimReview, FieldReference, ReferenceClaim, score_paper
from research_gap.understanding.strategy_model import OmniRouteExtraction, build_payload, load_engine2_settings
from research_gap.understanding.strategy_workflow import StrategyPaper, run_strategies

from test_rag import FixtureEncoder, stored_document


class OfflineModel:
    identity = "offline-strategy-model"
    route = "chatgpt/gpt-6-luna"
    fields = dict(zip(FIELDS, ("latency", "pruning", "samples", "accuracy", "improved", "battery"), strict=True))

    def __init__(self):
        self.calls = []

    def source_size(self, text):
        return len(text.encode())

    def input_size(self, payload):
        return len(json.dumps(payload, ensure_ascii=False).encode()) + 128

    def complete(self, payload, timeout):
        self.calls.append(payload)
        instruction = payload["messages"][0]["content"]
        evidence = json.loads(payload["messages"][1]["content"])["evidence"]
        result = {name: [] for name in FIELDS}
        for field, marker in self.fields.items():
            if "Fill only" in instruction and f"Fill only {field};" not in instruction:
                continue
            if field == "limitations" and "Fill only" not in instruction:
                continue
            for part in evidence:
                if marker in part["text"].casefold():
                    result[field].append({"subject": "study", "attribute": field, "value": marker,
                                          "qualifiers": [], "polarity": "positive", "evidence_ids": [part["id"]]})
                    break
        if payload["response_format"]["json_schema"]["name"] == "FieldBatchClaims":
            result["principal_result"] = None
        return InferenceReply(content=json.dumps(result), served_model=self.route,
                              input_tokens=self.input_size(payload), output_tokens=20)


class OfflineSupport:
    identity = "independently-checked-fixture"

    def check(self, field, claim, passages):
        return "supported" if OfflineModel.fields[field] == claim.value and any(
            claim.value in part.quote.casefold() for part in passages
        ) else "insufficient"


class OfflineFullSupport(OfflineSupport):
    def check(self, field, claim, passages):
        verdict = super().check(field, claim, passages)
        return "fully_supported" if verdict == "supported" else verdict


class UnderstandingStrategiesTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.folder / "jobs.sqlite")
        self.jobs.initialize()
        self.repo = AcquisitionRepository(self.jobs, self.jobs.submit(SubmitResearch(idea="latency")))
        self.source = stored_document(self.repo, "paper", pages=(
            "The latency study used pruning and 100 samples. Accuracy improved and battery use was not measured.",
        ))
        self.corpus, *_ = self.repo.summary()
        self.index = PassageIndex.persistent(self.repo, ChunkConfig(embedding_identity=FixtureEncoder.identity),
                                             FixtureEncoder(), self.folder / "vectors")
        self.settings = StrategySettings(input_rate=1, output_rate=2, cost_limit=1)
        self.model = OfflineModel()

    def test_field_reader_expands_local_ids_before_individual_verification(self):
        settings = self.settings.model_copy(update={"verification_mode": "field_individual"})
        def run():
            return run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id,
                                  model=self.model, settings=settings, support=OfflineFullSupport(), strategies=("C",))[0]
        result = run()
        profile = result.papers[0]
        self.assertEqual(profile.document_read_characters, profile.canonical_characters)
        self.assertEqual(json.loads(self.model.calls[0]["messages"][1]["content"])["evidence"][0]["id"], "1")
        self.assertTrue(all(c.verdict == "fully_supported" and c.citations for c in profile.claims))
        self.assertEqual(len(profile.claims), 6)
        self.assertTrue(all(p.id != "1" for c in profile.claims for p in c.citations))
        with patch.object(self.model, "complete", side_effect=AssertionError("unexpected dispatch")):
            self.assertEqual(run(), result)

    def test_one_verification_call_goes_to_explicit_principal_result(self):
        settings = StrategySettings(verification_mode="field_individual", verification_calls=1, followups=0)
        def respond(payload, timeout):
            if payload["response_format"]["json_schema"]["name"] == "FullSupportReply":
                sent = json.loads(payload["messages"][1]["content"])
                checked = sent["claim"]
                self.assertEqual(checked["value"], "Accuracy improved")
                proof = [{"claim": sent["claim_clauses"][0], "spans": [
                    {"passage_id": sent["evidence"][0]["id"], "quote": "Accuracy improved", "qualifier": None}
                ]}]
                return InferenceReply(content=json.dumps({"verdict": "fully_supported", "uncovered_parts": [],
                                                          "clauses": proof}), served_model=self.model.route,
                                      input_tokens=100, output_tokens=10)
            reply = OfflineModel.complete(self.model, payload, timeout)
            data = json.loads(reply.content)
            data["principal_result"] = {**data["findings"][0], "value": "Accuracy improved",
                                        "metric": "Accuracy", "comparator": None, "magnitude": None}
            data["findings"][0]["value"] = "100 samples"
            return reply.model_copy(update={"content": json.dumps(data)})

        with patch.object(self.model, "complete", side_effect=respond):
            run, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id,
                                  model=self.model, settings=settings, strategies=("C",))
        self.assertEqual(run.usage.calls_by_phase, {"reading": 1, "verification": 1})
        principal = run.papers[0].profile.principal_result
        self.assertEqual((principal.status, principal.evidence_level, principal.metric),
                         ("stated", "verified", "Accuracy"))
        self.assertIn("Accuracy improved", principal.quote)
        self.assertTrue(all(c.verdict == "unavailable" for c in run.papers[0].claims if not c.principal))

    def test_worker_runs_all_arms_and_replays_without_dispatch(self):
        def compare():
            return run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, model=self.model,
                                  settings=self.settings, support=OfflineSupport())

        a, b, c = compare()
        self.assertEqual([run.strategy for run in (a, b, c)], ["A", "B", "C"])
        self.assertEqual([run.usage.calls for run in (a, b, c)], [6, 1, 2])
        self.assertEqual([run.papers[0].profile.fields["limitations"].extraction.status for run in (a, b, c)],
                         ["supported", "unreported", "supported"])
        self.assertTrue(all(run.usage.estimated_cost and run.usage.output_tokens for run in (a, b, c)))
        self.assertEqual(len({call["temperature"] for call in self.model.calls}), 1)
        claim = b.papers[0].claims[0]
        citation = claim.citations[0]
        analyst = StrategyAnalyst(self.index, "B", self.model, self.settings, OfflineSupport(), HybridPolicy())
        self.assertEqual(analyst.citation(self.source, self.corpus.id, citation.id), citation)
        self.assertIsNone(analyst.citation(self.source, "foreign-corpus", citation.id))
        with patch.object(self.model, "complete", side_effect=AssertionError("unexpected dispatch")):
            self.assertEqual(compare(), (a, b, c))

    def test_tight_context_keeps_slices_unexamined_without_dispatch(self):
        settings = self.settings.model_copy(update={"context_tokens": 500, "output_tokens": 60})
        run, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, model=self.model,
                              settings=settings, support=OfflineSupport(), strategies=("B",))
        self.assertEqual(run.usage.calls, 0)
        result = run.papers[0]
        self.assertEqual(result.planned_source_slices, result.unexamined_source_slices)
        self.assertIn("context_limit", result.diagnostics)
        self.assertEqual(result.profile.fields["metrics"].extraction.status, "insufficient_evidence")

    def test_batched_reader_keeps_verification_separate_and_deduplicates(self):
        source = stored_document(self.repo, "repeated", pages=("accuracy " * 35,))
        corpus, *_ = self.repo.summary()
        original = self.model.complete
        sent = []

        def reply(payload, timeout):
            request = json.loads(payload["messages"][1]["content"])
            if "claims" not in request:
                sent.append("reading")
                return original(payload, timeout)
            sent.append("verification")
            self.assertEqual(len(request["claims"]), 1)
            claim, = request["claims"]
            payload = json.dumps({"assessments": [{"claim_id": claim["id"], "verdict": "supported",
                                                     "evidence_ids": claim["allowed_evidence_ids"][:1]}]})
            return InferenceReply(served_model=self.model.route, content=payload, input_tokens=200, output_tokens=40)

        settings = self.settings.model_copy(update={"verification_mode": "batched", "verification_calls": 1,
                                                   "source_tokens": 80, "paper_calls": 4})
        with patch.object(self.model, "complete", side_effect=reply):
            run, = run_strategies(self.index, (StrategyPaper(source),), corpus.id, model=self.model,
                                  settings=settings, strategies=("B",))
        self.assertEqual(sent, ["reading", "reading", "reading", "verification"])
        self.assertEqual(run.usage.calls_by_phase, {"reading": 3, "verification": 1})
        self.assertEqual(run.papers[0].unverified_claims, 0)
        self.assertEqual(run.papers[0].profile.fields["metrics"].extraction.status, "supported")
        self.assertGreater(run.papers[0].document_read_characters, 160)

    def test_batched_foreign_citation_never_supports_claim(self):
        original = self.model.complete

        def reply(payload, timeout):
            request = json.loads(payload["messages"][1]["content"])
            if "claims" not in request:
                return original(payload, timeout)
            items = [{"claim_id": item["id"], "verdict": "supported", "evidence_ids": ["foreign"]}
                     for item in request["claims"]]
            return InferenceReply(served_model=self.model.route, content=json.dumps({"assessments": items}),
                                  input_tokens=200, output_tokens=40)
        settings = self.settings.model_copy(update={"verification_mode": "batched", "verification_calls": 1})
        with patch.object(self.model, "complete", side_effect=reply):
            run, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, model=self.model,
                                  settings=settings, strategies=("B",))
        self.assertEqual(run.usage.calls_by_phase.get("verification"), 1)
        self.assertGreater(run.papers[0].unverified_claims, 0)
        self.assertTrue(all(claim.verdict != "supported" for claim in run.papers[0].claims))

    def test_reading_preserves_token_room_for_verification(self):
        source = stored_document(self.repo, "long", pages=("accuracy " * 38,))
        corpus, *_ = self.repo.summary()
        original = self.model.complete

        def reply(payload, timeout):
            request = json.loads(payload["messages"][1]["content"])
            if "claims" not in request:
                return original(payload, timeout).model_copy(update={"output_tokens": 400})
            claim, = request["claims"]
            content = json.dumps({"assessments": [{"claim_id": claim["id"], "verdict": "supported",
                                                   "evidence_ids": claim["allowed_evidence_ids"][:1]}]})
            return InferenceReply(served_model=self.model.route, content=content, input_tokens=200, output_tokens=40)

        settings = self.settings.model_copy(update={"verification_mode": "batched", "verification_calls": 2,
                                                    "output_tokens": 500, "paper_output_tokens": 1100,
                                                    "source_tokens": 80})
        with patch.object(self.model, "complete", side_effect=reply):
            run, = run_strategies(self.index, (StrategyPaper(source),), corpus.id, model=self.model,
                                  settings=settings, strategies=("B",))
        self.assertEqual(run.usage.calls_by_phase, {"reading": 1, "verification": 1})
        self.assertEqual(run.papers[0].profile.fields["metrics"].extraction.status, "supported")

    def test_interruption_charges_reservation_and_reuses_settled_retry(self):
        arguments = dict(model=self.model, settings=self.settings, support=OfflineSupport(), strategies=("B",))
        with patch.object(self.model, "complete", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, **arguments)
        run, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, **arguments)
        self.assertEqual((run.usage.calls, run.usage.unresolved_calls), (2, 1))
        self.assertGreater(run.usage.charged_tokens, run.usage.input_tokens + run.usage.output_tokens)
        with patch.object(self.model, "complete", side_effect=AssertionError("unexpected retry")):
            replay, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, **arguments)
        self.assertEqual(replay, run)

    def test_wrong_citation_and_duplicate_output_keys_are_not_published(self):
        good = self.model.complete

        def reply(payload, timeout):
            original = good(payload, timeout)
            if len(self.model.calls) == 1:
                return original.model_copy(update={"content": '{"problem":[],' + original.content[1:]})
            data = json.loads(original.content)
            data["metrics"][0]["evidence_ids"] = ["different-version"]
            return original.model_copy(update={"content": json.dumps(data)})

        with patch.object(self.model, "complete", side_effect=reply):
            run, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, model=self.model,
                                  settings=self.settings, support=OfflineSupport(), strategies=("B",))
        self.assertEqual(run.usage.calls, 2)
        self.assertIn("invalid_citation", run.papers[0].diagnostics)
        self.assertEqual(run.papers[0].profile.fields["metrics"].extraction.status, "insufficient_evidence")
        paper = run.papers[0]
        references = tuple(FieldReference(field=field, claims=(ReferenceClaim(id=field, indexed_text_available=True),))
                           for field in FIELDS)
        reviews = tuple(ClaimReview(claim_id=claim.id,
                                    verdict="supported" if claim.citations else "unsupported",
                                    reference_ids=(claim.field,) if claim.citations else (),
                                    correct_citations=len(claim.citations), citations_support_claim=bool(claim.citations))
                        for claim in paper.claims)
        counts = score_paper(paper, references, reviews)
        self.assertEqual((counts["metrics"]["citations"], counts["metrics"]["correct_citations"]), (1, 0))
        self.assertEqual(counts["metrics"]["unsupported_proposals"], 1)

    def test_separate_support_request_is_metered_and_budgeted(self):
        original = self.model.complete

        def reply(payload, timeout):
            if payload["response_format"]["json_schema"]["name"] == "SupportReply":
                self.model.calls.append(payload)
                return InferenceReply(served_model=self.model.route, content='{"verdict":"contradicted"}',
                                      input_tokens=self.model.input_size(payload), output_tokens=10)
            return original(payload, timeout)

        with patch.object(self.model, "complete", side_effect=reply):
            run, = run_strategies(self.index, (StrategyPaper(self.source),), self.corpus.id, model=self.model,
                                  settings=self.settings.model_copy(update={"paper_calls": 2}), strategies=("B",))
        self.assertEqual(run.usage.calls, 2)
        self.assertEqual(run.papers[0].claims[0].verdict, "contradicted")
        self.assertTrue(any(claim.verdict == "unavailable" for claim in run.papers[0].claims[1:]))
        self.assertEqual(run.papers[0].profile.status, "unavailable")

    def test_long_source_is_split_into_exact_replayable_slices(self):
        source = stored_document(self.repo, "long", pages=("accuracy " * 29 + "\n\n" + "battery " * 28,))
        corpus, *_ = self.repo.summary()
        settings = self.settings.model_copy(update={"source_tokens": 90})
        run, = run_strategies(self.index, (StrategyPaper(source),), corpus.id, model=self.model,
                              settings=settings, support=OfflineSupport(), strategies=("B",))
        result = run.papers[0]
        self.assertGreater(len(result.planned_source_slices), 4)
        self.assertFalse(result.unexamined_source_slices)
        analyst = StrategyAnalyst(self.index, "B", self.model, settings, OfflineSupport(), HybridPolicy())
        parts = tuple(analyst.citation(source, corpus.id, pid) for pid in result.planned_source_slices)
        self.assertEqual("".join(part.quote for part in parts), source.document.pages[0])
        self.assertEqual(len([c for c in result.claims if c.field == "metrics"]), 1)
        self.assertGreater(len(next(c for c in result.claims if c.field == "metrics").origins), 1)


class OmniRouteExtractionTests(TestCase):
    def test_dispatch_replay_never_exceeds_six_in_sixty_seconds(self):
        # HTTP dispatch timestamps from the final acceptance run, relative to the first.
        arrivals = (
            0, 29.333593, 63.006695, 81.512051, 117.216896, 160.338859,
            170.328368, 180.336509, 190.326827, 200.324105, 210.326895,
            220.337551, 230.334522, 240.337620, 250.336637, 260.329409,
            270.335266, 280.337924, 290.328918, 300.328086, 310.329678,
            320.327088, 330.338519, 340.333771, 350.330125, 360.330015,
            370.330643, 380.332341, 390.327385, 400.336514, 410.331334,
            420.326591, 430.337896, 440.335237,
        )
        self.assertEqual(sum(b - a < 60 for a, b in zip(arrivals, arrivals[6:])), 8)
        clock = [0.0]
        dispatched = []
        settings = StrategySettings(requests_per_minute=6, billing_mode="included_plan")

        def dispatch(*args):
            dispatched.append(clock[0])
            return {}

        gateway = type("Gateway", (), {"models": (settings.model,), "identity": "fixture",
                                        "chat": staticmethod(dispatch)})()
        model = OmniRouteExtraction(gateway, settings, OfflineModel(), qualified=True)
        with patch("research_gap.understanding.strategy_model.monotonic", lambda: clock[0]), patch(
                "research_gap.understanding.strategy_model.sleep", lambda t: clock.__setitem__(0, clock[0] + t)), patch.object(
                model, "_reply", return_value=InferenceReply()):
            for arrival in arrivals:
                clock[0] = max(clock[0], arrival)
                model.complete({}, 60)
        self.assertEqual(len(dispatched), len(arrivals))
        self.assertTrue(all(b - a >= 60 for a, b in zip(dispatched, dispatched[6:])))

    def test_engine2_reads_its_own_settings(self):
        with patch("research_gap.understanding.strategy_model.load_model_environment"), patch.dict("os.environ", {
            "RG_REASONING_MODEL": "",
            "RG_ENGINE2_SETTINGS": '{"model":"chatgpt/gpt-6-luna","prompt":"Engine 2 prompt","paper_tokens":2000}',
            "RG_ENGINE1_OMNIROUTE_SETTINGS": '{"prompt":"different","timeout":2}',
        }):
            settings = load_engine2_settings()
        self.assertEqual((settings.model, settings.prompt, settings.paper_tokens),
                         ("chatgpt/gpt-6-luna", "Engine 2 prompt", 2000))

    def test_qualified_mock_identity_finish_usage_and_cost(self):
        counter = OfflineModel()
        settings = StrategySettings(input_rate=2, output_rate=5, cached_input_rate=1, cost_limit=.1)
        responses = iter(("stop", "length", "wrong-model", "no-usage"))
        captured = []

        def respond(request):
            captured.append(request)
            phase = next(responses)
            data = {
                "model": "unexpected" if phase == "wrong-model" else "gpt-6-luna",
                "choices": [{"finish_reason": phase, "message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 20, "total_tokens": 140,
                          "prompt_tokens_details": {"cached_tokens": 40},
                          "completion_tokens_details": {"reasoning_tokens": 6}},
            }
            if phase == "no-usage":
                data.pop("usage")
            return httpx.Response(200, json=data)

        with httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as client:
            gateway = OmniRoute(client, "fixture-key", (settings.model,))
            payload = build_payload(settings, "extract", {}, BatchClaims)
            self.assertEqual(OmniRouteExtraction(gateway, settings, counter).complete(payload, 1).error,
                             "route_not_qualified")
            self.assertEqual(captured, [])
            adapter = OmniRouteExtraction(gateway, settings, counter, qualified=True)
            response = adapter.complete(payload, 1)
            self.assertEqual((response.served_model, response.input_tokens, response.output_tokens,
                              response.cached_input_tokens), (settings.model, 120, 20, 40))
            self.assertEqual((response.reported_model, response.reasoning_tokens), ("gpt-6-luna", 6))
            self.assertAlmostEqual(settings.estimate(120, 20, 40), .0003)
            self.assertEqual(adapter.complete(payload, 1).error, "incomplete_output")
            self.assertEqual(adapter.complete(payload, 1).error, "served_model_mismatch")
            self.assertEqual(adapter.complete(payload, 1).error, "served_model_mismatch")
            self.assertEqual(OmniRouteExtraction(gateway, settings, counter, qualified=True).complete(payload, 1).error,
                             "usage_unavailable")
        self.assertTrue(all(request.url.path == "/v1/providers/chatgpt/chat/completions" for request in captured))
        self.assertTrue(all(request.headers["X-OmniRoute-No-Log"] == "true" for request in captured))

    def test_included_plan_needs_no_prices_and_stops_on_gateway_429(self):
        settings = StrategySettings(billing_mode="included_plan", requests_per_minute=6)
        self.assertIsNone(settings.estimate(100, 20))
        batched = settings.model_copy(update={"verification_mode": "batched"})
        self.assertEqual(build_payload(batched, "extract", {}, BatchClaims)["max_completion_tokens"], 1468)
        captures = []

        def handler(request):
            captures.append(request)
            return httpx.Response(429, json={"error": {"message": "quota"}})

        with httpx.Client(transport=httpx.MockTransport(handler), trust_env=False) as client:
            gateway = OmniRoute(client, "fixture-key", (settings.model,))
            adapter = OmniRouteExtraction(gateway, settings, OfflineModel(), qualified=True)
            payload = build_payload(settings, "extract", {}, BatchClaims)
            self.assertEqual(adapter.complete(payload, 1).error, "provider_quota_or_rate_limit")
            self.assertEqual(adapter.complete(payload, 1).error, "provider_quota_or_rate_limit")
        self.assertEqual(len(captures), 1)

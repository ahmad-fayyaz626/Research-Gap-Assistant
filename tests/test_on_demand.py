"""Offline acceptance checks for one-paper evidence requests."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.contracts import ChunkConfig
from research_gap.rag.store import PassageIndex
from research_gap.understanding.field_profiles import field_settings, load_paper_handoff, WireSizeBound
from research_gap.understanding.on_demand import EvidenceBudget, EvidenceRequest, _context_ids, investigate_paper
from research_gap.understanding.strategy_contracts import InferenceReply
from test_acquisition import candidate, ranked
from test_rag import FixtureEncoder, stored_document


class EvidenceRequestsTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(root / "jobs.sqlite")
        self.jobs.initialize()
        self.repo = AcquisitionRepository(self.jobs, self.jobs.submit(SubmitResearch(idea="latency")))
        paper = ranked("named", candidate("named"))
        self.source = stored_document(self.repo, paper.id, version=paper.scored_version_id,
                                      pages=tuple(f"Experiment {i} measured latency against the baseline."
                                                  for i in range(15)))
        self.job = SimpleNamespace(status="completed", discovery=SimpleNamespace(selected=(paper,)))
        config = ChunkConfig(embedding_identity=FixtureEncoder.identity)
        self.index = PassageIndex.persistent(self.repo, config, FixtureEncoder(), root / "vectors")
        self.index.index(self.source)
        self.settings = field_settings(job_calls=30)
        self.request = EvidenceRequest(study_id="named", question="What did the paper measure?", field="metrics")
        self.calls = []

    def model(self, respond):
        def complete(payload, timeout):
            sent = json.loads(payload["messages"][1]["content"])
            self.calls.append(sent)
            return InferenceReply(content=json.dumps(respond(sent)), served_model=self.settings.model,
                                  input_tokens=60, output_tokens=30)
        return SimpleNamespace(route=self.settings.model, identity="evidence-fixture",
                               input_size=WireSizeBound().input_size, complete=complete)

    def run_request(self, request, model):
        with patch.object(self.jobs, "view", return_value=self.job):
            return investigate_paper(self.index, request, model, self.settings)

    def test_single_call_reads_twelve_passages_and_preserves_pending_work(self):
        request = self.request.model_copy(update={"budget": EvidenceBudget(max_calls=1)})
        model = self.model(lambda sent: {"claim": "The paper measured latency.",
                                        "evidence_ids": [sent["ranked_passages"][0]["id"]], "follow_up": None})
        result = self.run_request(request, model)
        self.assertEqual(len(self.calls[0]["ranked_passages"]), 12)
        self.assertEqual(result.status, "evidence_found_unverified")
        self.assertEqual(result.pending, ("verify_claim",))
        self.assertEqual((result.calls, result.papers_searched, result.iterations), (1, 1, 1))
        self.assertEqual(result, self.run_request(request, model))
        self.assertEqual(len(self.calls), 1)

    def test_call_limit_stops_before_follow_up(self):
        request = self.request.model_copy(update={"budget": EvidenceBudget(max_calls=1)})
        model = self.model(lambda _: {"claim": None, "evidence_ids": [], "follow_up": "What was the latency baseline?"})
        result = self.run_request(request, model)
        self.assertEqual(result.calls, 1)
        self.assertEqual(result.pending, ("read_evidence",))
        self.assertEqual(result.reason, "call_or_token_budget_or_unresolved_attempt")

    def test_one_anchored_retry_verifies_only_the_narrower_wording(self):
        narrow_state = []
        def respond(sent):
            if "ranked_passages" in sent:
                hit = sent["ranked_passages"][0]
                narrow_state.append(hit["text"])
                return {"claim": "The baseline comparison proved improved latency.", "evidence_ids": [hit["id"]],
                        "follow_up": None}
            narrow = narrow_state[0]
            supported = sent["claim"] == narrow
            return {"verdict": "fully_supported" if supported else "partially_supported",
                    "reason": "Limited to experiment 1.", "scope_qualifiers": ["Experiment 1"],
                    "uncovered_parts": [] if supported else ["Improved latency was not established."],
                    "clauses": [{"claim": sent["claim_clauses"][0],
                                 "spans": [{"passage_id": sent["evidence"][0]["id"],
                                            "quote": narrow, "qualifier": None}]}] if supported else [],
                    "narrower_claim": None if supported else narrow,
                    "narrowing_quote": None if supported else narrow}
        result = self.run_request(self.request, self.model(respond))
        narrow = narrow_state[0]
        self.assertEqual((result.status, result.claim, result.calls), ("verified", narrow, 3))
        self.assertEqual(result.citations[0].quote, narrow)
        with patch.object(self.jobs, "view", return_value=self.job):
            record, = load_paper_handoff(self.repo, index_config_key=self.index.config.key).papers
        self.assertEqual(record.verified_claim_count, 1)
        self.assertEqual(record.validate_gap(("metrics",), kind="hypothesis"), "verified_basis")

    def test_failed_retry_retains_a_cited_unverified_claim(self):
        def respond(sent):
            if "ranked_passages" in sent:
                return {"claim": "The experiments improved latency.",
                        "evidence_ids": [sent["ranked_passages"][0]["id"]], "follow_up": None}
            quote = sent["evidence"][0]["text"]
            return {"verdict": "partially_supported", "reason": "Outcome is missing.",
                    "uncovered_parts": ["Latency improvement."],
                    "scope_qualifiers": [], "narrower_claim": quote, "narrowing_quote": quote, "clauses": []}
        result = self.run_request(self.request, self.model(respond))
        self.assertEqual((result.status, result.calls), ("evidence_found_unverified", 3))
        self.assertTrue(result.citations)
        self.assertEqual(result.uncovered_parts, ("Latency improvement.",))
        with patch.object(self.jobs, "view", return_value=self.job):
            record, = load_paper_handoff(self.repo, index_config_key=self.index.config.key).papers
        self.assertEqual(record.verified_claim_count, 0)

    def test_uncited_number_comparator_and_scope_skip_semantic_call(self):
        def respond(sent):
            self.assertIn("ranked_passages", sent)
            return {"claim": "Latency fell 15% against ResNet only on the test set.",
                    "evidence_ids": [sent["ranked_passages"][0]["id"]], "follow_up": None}
        result = self.run_request(self.request, self.model(respond))
        self.assertEqual((result.status, result.calls), ("evidence_found_unverified", 1))
        self.assertIn("number or unit: 15%", result.uncovered_parts)
        self.assertIn("scope: only", result.uncovered_parts)
        self.assertIn("scope: on the test set", result.uncovered_parts)
        self.assertIn("comparator: resnet", result.uncovered_parts)

    def test_late_ranked_cutoff_gets_two_adjacent_same_page_chunks_first(self):
        def part(name, text, page=2):
            return SimpleNamespace(id=name, quote=text, page=page)

        first = [part(str(i), "A complete sentence.") for i in range(10)]
        cut = part("cut", "Our experiments achieved similar accuracy at relative costs of")
        numeric = part("numbers", "30% on SVHN, 20% on CIFAR10 and 42% on Tiny-ImageNet (Fei-Fei")
        close = part("close", "et al., 2014) datasets.")
        after = part("after", "References", page=3)
        ranked = [p.id for p in first] + ["cut", "after"]
        ordered = (*first, cut, numeric, close, after)
        self.assertEqual(_context_ids(ordered, ranked, set())[:2], ["numbers", "close"])
        self.assertNotIn("numbers", _context_ids(ordered, ranked, {"numbers"}))
        self.assertNotIn("close", _context_ids(ordered, ranked, {"numbers"}))

    def test_one_claim_can_cite_metric_and_result_in_the_same_request(self):
        def respond(sent):
            if "ranked_passages" in sent:
                passages = sent["ranked_passages"][:2]
                return {"claim": "The paper measured latency against the baseline.",
                        "evidence_ids": [p["id"] for p in passages], "follow_up": None}
            self.assertEqual(len(sent["evidence"]), 2)
            return {"verdict": "fully_supported", "reason": "Latency and baseline cited.",
                    "scope_qualifiers": [], "uncovered_parts": [], "narrower_claim": None, "narrowing_quote": None,
                    "clauses": [{"claim": sent["claim_clauses"][0], "spans": [
                        {"passage_id": p["id"], "quote": p["text"], "qualifier": None} for p in sent["evidence"]
                    ]}]}
        result = self.run_request(self.request, self.model(respond))
        self.assertEqual((result.status, result.calls), ("verified", 2))
        self.assertEqual(len({p.id for p in result.citations}), 2)

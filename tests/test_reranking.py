"""Check that optional reranking preserves the scoped citation and replay contract."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipUnless
from unittest.mock import patch

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from research_gap.rag.hybrid import HybridPolicy, HybridRetriever
from research_gap.rag.reranking import BatchScores, LocalCrossEncoder, RerankingConfig, RerankingRetriever
from research_gap.rag.retrieval import LocalRetriever
from research_gap.rag.store import PassageIndex
from research_gap.understanding.contracts import AnalysisLimits
from research_gap.understanding.model import FixtureFact, FixtureModel, FixtureSupport, OfflineFixture
from research_gap.understanding.reranking import start_reranking_analyst

from test_rag import FixtureEncoder, stored_document


class FixtureScorer:
    def __init__(self, fail_on=None):
        self.calls = 0
        self.fail_on = fail_on

    def score_batch(self, query, passages, deadline):
        self.calls += 1
        if self.calls == self.fail_on:
            return BatchScores(reason="rerank_time_limit")
        return BatchScores(tuple(5.0 if "Seed" in passage else 0.0 for passage in passages))


class RerankingTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.folder / "jobs.sqlite")
        self.jobs.initialize()
        self.ids = self.jobs.submit(SubmitResearch(idea="latency"))
        self.repo = AcquisitionRepository(self.jobs, self.ids)
        self.source = stored_document(self.repo, "selected", pages=("A latency metric.", "Seed result."))
        self.index = PassageIndex.persistent(self.repo, ChunkConfig(embedding_identity=FixtureEncoder.identity),
                                             FixtureEncoder(), self.folder / "vectors")
        self.index.index(self.source)
        self.corpus, *_ = self.repo.summary()
        self.query = RetrievalQuery(**self.ids.model_dump(), corpus_id=self.corpus.id, query="metrics", top_k=2,
                                    paper=PaperScope(document_id=self.source.document.id, study_id=self.source.study_id,
                                                     version_id=self.source.acquired_version_id))
        self.baseline = HybridRetriever(LocalRetriever(self.index), HybridPolicy())

    def test_optional_ordering_preserves_passages_and_rejects_wrong_scope(self):
        scorer = FixtureScorer()
        retriever = RerankingRetriever(self.baseline, RerankingConfig(batch_size=1), scorer)
        original = self.baseline.result(self.baseline.candidates(self.query, self.source, "metrics"), self.query)
        pool = retriever.candidates(self.query, self.source, "metrics")
        result = retriever.result(pool, self.query)
        self.assertEqual(result.hits[0].passage.quote, "Seed result.")
        self.assertEqual({hit.passage for hit in original.hits}, {hit.passage for hit in result.hits})
        calls = scorer.calls
        wrong = self.query.model_copy(update={
            "paper": self.query.paper.model_copy(update={"version_id": "other"}),
        })
        self.assertEqual(retriever.result(pool, wrong).status, "no_index")
        self.assertEqual(scorer.calls, calls)

    def test_late_failed_batch_keeps_entire_baseline_order(self):
        scorer = FixtureScorer(fail_on=2)
        retriever = RerankingRetriever(self.baseline, RerankingConfig(batch_size=1), scorer)
        pool = retriever.candidates(self.query, self.source, "metrics")
        result = retriever.result(pool, self.query)
        original = self.baseline.result(pool, self.query)
        self.assertEqual(result.hits, original.hits)
        self.assertEqual(result.reason, "rerank_time_limit")
        self.assertIn(result.reason, pool.diagnostics)

    def test_replay_reuses_order_and_keeps_reranker_configuration(self):
        fact = FixtureFact(field="findings", value="Seed result", source_text="Seed result.")
        fixture = OfflineFixture(proposals=(fact,), supported=(fact,))
        model, support = FixtureModel(fixture), FixtureSupport(fixture)
        limits = AnalysisLimits(model_calls=12, token_budget=96, tokens_per_call=8, seconds=60)
        config = RerankingConfig()
        analyst = start_reranking_analyst(self.index, model, support, limits, config)
        analyst.hybrid.scorer = FixtureScorer()
        self.assertTrue(analyst._ranked_field(self.query, self.source, "findings", "", None)[0])
        checkpoint = analyst.repository.retrieval(self.source.document.id, "findings")
        fresh = start_reranking_analyst(self.index, model, support, limits, config)
        with patch.object(fresh.hybrid, "candidates", side_effect=AssertionError("checkpoint recomputed")):
            self.assertEqual(fresh._ranked_field(self.query, self.source, "findings", "", None), checkpoint)
        fresh.hybrid.scorer = FixtureScorer()
        self.assertEqual(fresh.analyze(self.source, self.corpus.id).fields["findings"].extraction.status, "supported")
        with self.assertRaisesRegex(ValueError, "resume with the same"):
            start_reranking_analyst(self.index, model, support, limits, RerankingConfig(pool_size=50))


@skipUnless(os.getenv("RG_TEST_PINNED_MINILM") == "1", "requires the pinned offline MiniLM model")
class PinnedCrossEncoderTests(TestCase):
    def test_local_ranking_and_oversized_pair(self):
        import torch

        torch.set_num_threads(4)
        encoder = LocalCrossEncoder(RerankingConfig())
        # This assertion checks inference and token preflight, so exclude cold model loading.
        encoder._load()
        query = "Which planet is called the red planet?"
        result = encoder.score_batch(query, ("Mars is the red planet.", "Earth has one moon."), monotonic() + 20)
        self.assertIsNone(result.reason)
        self.assertGreater(*result.values)
        with patch.object(encoder._load(), "predict", side_effect=AssertionError("oversized inference")):
            overflow = encoder.score_batch(query, ("Mars " * 600,), monotonic() + 20)
        self.assertEqual(overflow.reason, "rerank_pair_token_limit")
        self.assertGreater(overflow.token_lengths[0], 512)

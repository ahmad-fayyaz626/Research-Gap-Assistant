"""Verify scoped lexical recovery, immutable sources, and bounded review."""

from hashlib import sha256
from pathlib import Path
from sqlite3 import OperationalError
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from research_gap.acquisition.contracts import AcquisitionOutcome
from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.contracts import PaperVersion, ProviderReference, SourceDocument
from research_gap.document import DocumentPage, DocumentRegion, DocumentRepresentation, SourceLine
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from research_gap.rag.field_queries import field_queries
from research_gap.rag.hybrid import HybridPolicy, HybridRetriever
from research_gap.rag.retrieval import LocalRetriever
from research_gap.rag.store import PassageIndex

from test_rag import FixtureEncoder, stored_document


class HybridRetrievalTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.folder / "jobs.sqlite")
        self.jobs.initialize()
        self.repo = self.repository()
        self.index = self.make_index(self.repo)
        self.retriever = HybridRetriever(LocalRetriever(self.index), HybridPolicy())

    def repository(self):
        return AcquisitionRepository(self.jobs, self.jobs.submit(SubmitResearch(idea="latency")))

    def make_index(self, repo):
        encoder = FixtureEncoder()
        return PassageIndex.persistent(repo, ChunkConfig(embedding_identity=encoder.identity), encoder,
                                       self.folder / "vectors")

    def query(self, outcome, corpus_id=None):
        return RetrievalQuery(session_id=outcome.session_id, job_id=outcome.job_id, corpus_id=corpus_id,
                              paper=PaperScope(study_id=outcome.study_id, version_id=outcome.acquired_version_id,
                                               document_id=outcome.document.id),
                              query="metrics")

    def test_existing_dense_rows_backfill_lexical_and_retry_atomically(self):
        source = stored_document(self.repo, "study", pages=("A latency metric.", "A benchmark accuracy metric."))
        status = self.index.index(source)
        with patch("research_gap.rag.lexical._searchable", side_effect=["latency", OperationalError("fail")]):
            self.assertFalse(self.retriever.lexical.prepare(status, monotonic() + 3))
        self.assertTrue(self.retriever.lexical.prepare(status, monotonic() + 3))
        self.assertTrue(self.retriever.lexical.prepare(status, monotonic() + 3))
        hits = self.retriever.lexical.rank(status, 'metric OR "bad syntax"', 10, (), monotonic() + 3)
        self.assertEqual(set(hits), {p.id for p in self.index.passages(source.document.id)})
        self.assertEqual(len(hits), 2)
        with patch.object(self.retriever.lexical, "prepare", return_value=False):
            pool = self.retriever.candidates(self.query(source), source, "metrics")
        self.assertIn("lexical_index_unavailable", pool.diagnostics)
        self.assertTrue(self.retriever.result(pool, self.query(source)).hits)

    def test_version_session_corpus_and_exclusions(self):
        one = stored_document(self.repo, "selected", pages=("A latency metric.",))
        corpus, *_ = self.repo.summary()
        other_repo = self.repository()
        foreign = stored_document(other_repo, "selected", version="v2", pages=("A hidden latency metric.",))
        self.make_index(other_repo).index(foreign)
        self.index.index(one)
        query = self.query(one, corpus.id)
        pool = self.retriever.candidates(query, one, "metrics")
        self.assertEqual(len(pool.ids), 1)
        self.assertTrue(pool.dense and pool.lexical)
        self.assertEqual(self.retriever.candidates(self.query(foreign), foreign, "metrics").ids, set())
        stale = self.index.status(one.document.id).model_copy(update={"version_id": "v2"})
        self.assertEqual(self.retriever.lexical.rank(stale, "metric", 10, (), monotonic() + 3), ())
        wrong = query.model_copy(update={"paper": query.paper.model_copy(update={"version_id": "v2"})})
        self.assertEqual(self.retriever.result(self.retriever.candidates(wrong, one, "metrics"), wrong).status,
                         "no_index")
        missing = query.model_copy(update={"corpus_id": "missing"})
        self.assertFalse(self.retriever.candidates(missing, one, "metrics").ids)
        excluded = query.model_copy(update={"exclude_passage_ids": tuple(pool.ids)})
        self.assertFalse(self.retriever.candidates(excluded, one, "metrics").ids)

    def test_citation_dense_chunk_distinguishes_references_from_results(self):
        from research_gap.rag.sections import citation_dense_chunk

        self.assertTrue(citation_dense_chunk("[12] A. Doe et al. Prior work, 2020. [13] B. Roe et al. Prior work, 2021."))
        self.assertTrue(citation_dense_chunk("ACM Conference on Data Mining, pp. 535-541 (2006)"))
        self.assertFalse(citation_dense_chunk("We show improved accuracy over [12] and [13] (Doe et al., 2020)."))

    def test_bibliography_is_filtered_but_remains_in_validated_review(self):
        def region(name, text, top):
            return DocumentRegion(id=name, text=text, text_sha256=sha256(text.encode()).hexdigest(),
                                  parser_revision="fixture", order_revision="fixture",
                                  lines=(SourceLine(start=0, end=len(text), box=(10., top, 200., top + 9)),))

        session, job = self.repo.scope
        digest = "a" * 64
        regions = (region("body", "We measured latency using a benchmark.", 10),
                   region("heading", "References", 25),
                   region("entry", "[1] A. Doe, B. Roe. Measuring latency. arXiv preprint, 2024.", 40),
                   region("tail", "latency estimation. In Proceedings of IEEE, 2024.", 55),
                   region("appendix", "This prose records an additional latency result.", 70))
        page = DocumentPage(number=1, width=300, height=400, rotation=0, crop_box=(0, 0, 300, 400),
                            status="complete", regions=regions)
        manifest = DocumentRepresentation(id="fixture-manifest", source_id="fixture", pdf_sha256=digest,
                                          policy_revision="fixture", pages=(page,))
        document = SourceDocument(id="fixture", session_id=session, version_id="v1", availability="full_text",
                                  parsing="parsed", representation_id=manifest.id)
        source = AcquisitionOutcome(
            session_id=session, job_id=job, study_id="study", scored_version_id="v1", acquired_version_id="v1",
            paper_version=PaperVersion(id="v1", study_id="study", kind="unknown",
                                       providers=(ProviderReference(provider="core", work_id="v1"),)),
            document=document, sha256=digest, representation=manifest,
        )
        self.repo.admit("study", "v1", 45)
        self.repo.commit(source)
        self.index.index(source)
        query = self.query(source)
        pool = self.retriever.candidates(query, source, "metrics")
        self.assertEqual({pool.passages[pid].region_id for pid in pool.ids}, {"body", "appendix"})
        window = self.retriever.review(query, source, max_passages=2, deadline=monotonic() + 3)
        self.assertEqual([item.region_id for item in window.passages], ["body", "heading"])
        self.assertTrue(window.has_more)
        next_window = self.retriever.review(query, source, after=window.passages[-1].id,
                                            max_passages=2, deadline=monotonic() + 3)
        self.assertEqual([item.region_id for item in next_window.passages], ["entry", "tail"])
        self.assertEqual([item.region_id for item in self.retriever.review(
            query, source, after=next_window.passages[-1].id, deadline=monotonic() + 3).passages], ["appendix"])
        self.assertTrue(next_window.has_more)
        self.assertEqual(self.retriever.review(query, source, after="wrong", deadline=monotonic() + 3).reason,
                         "invalid_review_cursor")
        self.assertFalse(self.retriever.review(query, source, deadline=monotonic() - 1).passages)

    def test_field_fusion_prioritizes_the_requested_query(self):
        from unittest.mock import patch

        source = stored_document(self.repo, "study", abstract="Pruning cut compute and raised error.")
        self.index.index(source)
        query = self.query(source).model_copy(update={"query": "accuracy at half the compute"})
        with patch.object(self.retriever.lexical, "rank", wraps=self.retriever.lexical.rank) as rank:
            self.retriever.candidates(query, source, "findings", focus_query=query.query)
        self.assertEqual(rank.call_args_list[0].args[1], "accuracy at half the compute")

    def test_queries_are_deterministic_and_field_aware(self):
        source = stored_document(self.repo, "study", abstract="The accuracy metric is measured using Foobar.")
        queries = field_queries(source, "metrics", "Local paper")
        self.assertEqual(queries, field_queries(source, "metrics", "Local paper"))
        self.assertIn("Local paper", queries[1])
        self.assertIn("foobar", queries[2])
        self.assertNotEqual(queries, field_queries(source, "limitations", "Local paper"))

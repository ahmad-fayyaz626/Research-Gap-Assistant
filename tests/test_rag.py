"""Verify real local Chroma storage with deterministic offline embeddings."""

from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from research_gap.acquisition.contracts import AcquisitionOutcome
from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.contracts import PaperVersion, ProviderReference, SourceDocument
from research_gap.embeddings import LocalSentenceEncoder
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from research_gap.rag.retrieval import LocalRetriever
from research_gap.rag.store import PassageIndex


class FixtureTokenizer:
    max_input_tokens = 512
    special_tokens = 2

    def token_offsets(self, text):
        return [match.span() for match in re.finditer(r"\S+", text)]


class FixtureEncoder(FixtureTokenizer):
    identity = "offline-fixture-v1"

    def encode_passages(self, texts, *, max_content_tokens=None):
        return [[1.0, 0.0] if "latency" in text else [0.0, 1.0] for text in texts]


class LocalEncoderTests(unittest.TestCase):
    def test_model_load_is_pinned_and_local_only(self):
        constructor = Mock()
        encoder = LocalSentenceEncoder("local-model", "fixed-revision")
        with patch.dict(sys.modules, {"sentence_transformers": SimpleNamespace(SentenceTransformer=constructor)}):
            encoder.encode(["fixture text"])
            encoder.encode(["next fixture"])
        constructor.assert_called_once_with("local-model", revision="fixed-revision", local_files_only=True,
                                            device="cpu", trust_remote_code=False)
        constructor.return_value.encode.assert_called_with(["next fixture"], normalize_embeddings=True)


def stored_document(repo, study, *, version="v1", pages=(), abstract=None):
    session_id, job_id = repo.scope
    doc = SourceDocument(
        id=f"{session_id}-{study}-{version}", session_id=session_id, version_id=version,
        availability="full_text" if pages else "abstract_only" if abstract else "metadata_only",
        parsing="parsed" if pages else "not_attempted", pages=pages, abstract=abstract,
    )
    outcome = AcquisitionOutcome(
        session_id=session_id, job_id=job_id, study_id=study, scored_version_id=version, acquired_version_id=version,
        paper_version=PaperVersion(id=version, study_id=study, kind="unknown",
                                   providers=(ProviderReference(provider="core", work_id=version),)), document=doc,
    )
    repo.admit(study, version, 45)
    repo.commit(outcome)
    return outcome


class RagTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.folder / "jobs.sqlite")
        self.jobs.initialize()
        self.repo = self.new_repo()
        self.encoder = FixtureEncoder()
        self.config = ChunkConfig(embedding_identity=self.encoder.identity)
        self.index = self.new_index(self.repo)

    def new_repo(self):
        return AcquisitionRepository(self.jobs, self.jobs.submit(SubmitResearch(idea="edge paper")))

    def new_index(self, repo, name="vectors"):
        return PassageIndex.persistent(repo, self.config, self.encoder, self.folder / name)

    def query(self, outcome=None, **values):
        session_id, job_id = self.repo.scope
        paper = None if outcome is None else PaperScope(study_id=outcome.study_id,
                        version_id=outcome.acquired_version_id, document_id=outcome.document.id)
        return RetrievalQuery(session_id=session_id, job_id=job_id, paper=paper, query="latency", **values)

    def test_exact_pages_abstract_and_metadata_only(self):
        abstract = stored_document(self.repo, "abstract", abstract="A latency measurement.")
        page = stored_document(self.repo, "pages", pages=("A study. " * 200, "Another page. "))
        metadata = stored_document(self.repo, "metadata")
        self.assertEqual(self.index.index(metadata).status, "skipped_no_text")
        for outcome in (abstract, page):
            self.assertEqual(self.index.index(outcome).status, "indexed")
            passages = self.index.passages(outcome.document.id)
            self.assertTrue(passages)
            for passage in passages:
                source = outcome.document.pages[passage.page - 1] if passage.page else outcome.document.abstract
                self.assertEqual(source[passage.start:passage.end], passage.quote)
                self.assertLessEqual(len(self.encoder.token_offsets(passage.quote)), self.config.max_tokens)
        self.assertEqual(LocalRetriever(self.index).retrieve(self.query(metadata)).status, "no_index")

    def test_scope_snapshot_fallback_and_rebuild(self):
        chosen = stored_document(self.repo, "chosen", pages=("latency", "Seeded limitation"))
        starting, _, _ = self.repo.summary()
        added = stored_document(self.repo, "added", version="v2", pages=("latency",))
        foreign_repo = self.new_repo()
        foreign = stored_document(foreign_repo, "chosen", version="v2", pages=("latency",))
        self.new_index(foreign_repo).index(foreign)
        for outcome in (chosen, added):
            self.index.index(outcome)
        retriever = LocalRetriever(self.index)
        query = self.query(chosen, top_k=1)
        first = retriever.retrieve(query)
        self.assertEqual([hit.passage.quote for hit in first.hits], ["latency"])
        excluded_id = first.hits[0].passage.id
        expanded = self.query(chosen, exclude_passage_ids=(excluded_id,))
        self.assertEqual([hit.passage.quote for hit in retriever.retrieve(expanded).hits], ["Seeded limitation"])
        self.assertEqual([item.quote for item in retriever.neighbor_passages(query, excluded_id)], ["Seeded limitation"])
        self.assertEqual({hit.passage.document_id for hit in retriever.retrieve(self.query(corpus_id=starting.id)).hits},
                         {chosen.document.id})
        self.assertEqual(retriever.retrieve(self.query(foreign)).status, "no_index")
        wrong_version = query.model_copy(update={"paper": query.paper.model_copy(update={"version_id": "v2"})})
        self.assertEqual(retriever.retrieve(wrong_version).status, "no_index")
        rebuilt = self.new_index(self.repo, name="empty-vectors")
        rebuilt.rebuild_index()
        self.assertEqual(LocalRetriever(rebuilt).retrieve(query), first)

    def test_partial_vector_write_is_hidden_and_replayable(self):
        first = stored_document(self.repo, "first", pages=("latency",))
        second = stored_document(self.repo, "second", pages=("latency",))
        third = stored_document(self.repo, "third", pages=("latency",))
        collection = self.index.collection

        class FailAfterWrite:
            def upsert(self, **values):
                collection.upsert(**values)
                raise RuntimeError("test partial vector commit")

        self.assertEqual(self.index.index(first).status, "indexed")
        self.index.collection = FailAfterWrite()
        self.assertEqual(self.index.index(second).status, "failed")
        self.assertEqual(self.index.passages(second.document.id), ())
        self.index.collection = collection
        self.assertEqual(self.index.index(third).status, "indexed")
        self.assertEqual(LocalRetriever(self.index).retrieve(self.query(second)).status, "no_index")
        self.assertEqual(self.index.index(second).status, "indexed")
        self.assertEqual(len(self.index.passages(second.document.id)), 1)

"""Exercise exact token windows with the real, locally cached BGE tokenizer."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.contracts import SourceDocument
from research_gap.embeddings import EmbeddingTokenLimitError, LocalSentenceEncoder
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.chunker import chunk_document
from research_gap.rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from research_gap.rag.retrieval import LocalRetriever
from research_gap.rag.store import PassageIndex
from research_gap.understanding.evidence import resolve_hit
from test_rag import stored_document


@unittest.skipUnless(os.getenv("RG_TEST_PINNED_BGE") == "1", "requires the pinned BGE cache and CPU runtime")
class PinnedBgeChunkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch

        torch.set_num_threads(4)
        cls.encoder = LocalSentenceEncoder("BAAI/bge-small-en-v1.5", "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a")
        cls.config = ChunkConfig(embedding_identity=cls.encoder.identity)

    def test_exact_spans_cover_prose_long_paragraph_dense_text_and_mathematics(self):
        intro = "Early exit reduces inference latency on edge devices. " * 30 + "\n\n"
        pages = (
            intro + "Results\n\n" + "The latency percentile was measured under variable workload levels. " * 32,
            "Na⁺/K⁺-ATPase: eGFR ≤ 30 mL·min⁻¹·1.73m⁻²; p<0.01. " * 100,
            "This long paragraph has no blank line or separate section. " * 100,
            "∇·F = ∂F₁/∂x + ∂F₂/∂y; ∫₀¹ (x² + 𝛼·x) dx = ⅓ + 𝛼/2. " * 100,
        )
        doc = SourceDocument(id="token-doc", session_id="session", version_id="arxiv:paper-v2",
                             availability="full_text", parsing="parsed", pages=pages)
        passages = chunk_document(doc, "one-study", self.config, self.encoder)
        self.assertEqual(passages, chunk_document(doc, "one-study", self.config, self.encoder))
        self.assertEqual(passages[0].quote, intro)
        for number, source in enumerate(pages, start=1):
            chunks = [passage for passage in passages if passage.page == number]
            self.assertGreater(len(chunks), 1)
            self.assertEqual(chunks[0].start, 0)
            self.assertEqual(chunks[-1].end, len(source))
            for chunk in chunks:
                self.assertEqual(source[chunk.start:chunk.end], chunk.quote)
                count = len(self.encoder.token_offsets(chunk.quote))
                self.assertLessEqual(count, 400)
                self.assertLessEqual(count + self.encoder.special_tokens, 402)
            for before, after in zip(chunks, chunks[1:]):
                self.assertLess(before.start, after.start)
                self.assertLessEqual(after.start, before.end)
                overlap = source[after.start:before.end]
                self.assertLessEqual(len(self.encoder.token_offsets(overlap)), 50)
                self.assertTrue(before.quote.endswith(overlap) and after.quote.startswith(overlap))

    def test_special_tokens_are_checked_before_encoding(self):
        self.assertEqual((self.encoder.special_tokens, self.encoder.max_input_tokens), (2, 512))
        with self.assertRaises(EmbeddingTokenLimitError):
            self.encoder.encode_passages(["x " * 511])
        with self.assertRaises(EmbeddingTokenLimitError):
            self.encoder.encode_passages(["x " * 401], max_content_tokens=400)
        vectors = self.encoder.encode_passages(["x " * 400, "x " * 510])
        self.assertEqual(vectors.shape, (2, 384))

    def test_persistent_index_resolves_overlapping_citations_without_extra_study_slots(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as root:
            folder = Path(root)
            jobs = JobRepository(folder / "jobs.sqlite")
            jobs.initialize()
            ids = jobs.submit(SubmitResearch(idea="latency"))
            repo = AcquisitionRepository(jobs, ids)
            source = stored_document(repo, "paper", version="arxiv:paper-v2", abstract="x " * 600)
            index = PassageIndex.persistent(repo, self.config, self.encoder, folder / "chroma")
            status = index.index(source)
            self.assertEqual((status.status, status.passage_count), ("indexed", 2))
            first, second = index.passages(source.document.id)
            overlap = source.document.abstract[second.start:first.end]
            self.assertEqual(len(self.encoder.token_offsets(overlap)), 50)
            query = RetrievalQuery(**ids.model_dump(), query="x", top_k=2, paper=PaperScope(
                study_id=source.study_id, version_id=source.acquired_version_id, document_id=source.document.id,
            ))
            hits = LocalRetriever(index).retrieve(query).hits
            self.assertEqual(len(hits), 2)
            for hit in hits:
                self.assertEqual(hit.version_id, "arxiv:paper-v2")
                self.assertIsNone(hit.passage.page)
                self.assertTrue(resolve_hit(source, hit, index.passage(source.document.id, hit.passage.id)))
            self.assertEqual(index.index(source), status)
            self.assertEqual(repo.summary()[1], 1)
            self.assertEqual(index.collection.count(), 2)

            oversized = ChunkConfig(embedding_identity=self.encoder.identity, max_tokens=511)
            invalid_index = PassageIndex.persistent(repo, oversized, self.encoder, folder / "chroma")
            rejected = invalid_index.index(source)
            self.assertEqual((rejected.status, rejected.reason), ("failed", "EmbeddingTokenLimitError"))
            self.assertEqual(invalid_index.collection.count(), 0)

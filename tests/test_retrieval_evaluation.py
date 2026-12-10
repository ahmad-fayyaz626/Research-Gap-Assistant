"""Protect evidence denominators against overlap and unavailable pages."""

from types import SimpleNamespace
import unittest

from research_gap.retrieval_evaluation import GoldSpan, evidence_ranks


class RetrievalEvaluationTests(unittest.TestCase):
    def test_only_first_containing_chunk_counts_and_anchor_must_match_page(self):
        gold = (GoldSpan(page=2, start=20, end=30, locator="reviewed sentence"),
                GoldSpan(page=4, locator="unavailable source page"))
        hits = tuple(SimpleNamespace(rank=rank, passage=SimpleNamespace(page=page, start=start, end=end))
                     for rank, page, start, end in ((1, 1, 0, 40), (2, 2, 24, 80), (3, 2, 0, 35), (4, 2, 15, 45)))
        self.assertEqual(evidence_ranks(hits, gold), ([3, None], 1))

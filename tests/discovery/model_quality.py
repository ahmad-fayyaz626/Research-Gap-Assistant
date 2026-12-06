"""Opt-in quality check against the small synthetic ranking pool."""

import json
import os
import unittest

from research_gap.contracts import ResearchSession
from research_gap.discovery.contracts import DiscoveryRequest, Record
from research_gap.discovery.ranking import LocalEmbeddings, rank, study_groups

from .test_ranking import POOL


class LocalModelQuality(unittest.TestCase):
    def test_rank_labeled_pool(self):
        pool = json.loads(POOL.read_text(encoding="utf-8"))
        titles = pool["distractors"] + pool["relevant"]
        relevant = set(pool["relevant"])
        records = [Record(source="openalex", work_id=f"W{i}", title=title)
                   for i, title in enumerate(titles)]
        request = DiscoveryRequest(
            session=ResearchSession(id="quality", idea=pool["topic"]), job_id="quality",
        )
        model = LocalEmbeddings(os.environ["RG_EMBEDDING_MODEL"], os.environ["RG_EMBEDDING_REVISION"])
        selected, _ = rank(request, study_groups(records)[0], model)
        actual = [row.versions[0].title for row in selected]
        self.assertEqual(len(selected), 25)
        self.assertIn(actual[0], relevant)
        for k in (5, 10, 20):
            precision = sum(title in relevant for title in actual[:k]) / k
            baseline = sum(title in relevant for title in titles[:k]) / k
            print(f"Local model P@{k}: {precision:.2f}; synthetic provider order: {baseline:.2f}")

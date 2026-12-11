from datetime import date
import json
from pathlib import Path
import unittest

from research_gap.contracts import ResearchSession
from research_gap.discovery.contracts import DiscoveryRequest, Record
from research_gap.discovery.ranking import eligibility, rank, study_groups

POOL = Path(__file__).parent / "fixtures/ranking-pool.json"


class FixedRanker:
    identity = "frozen-score-oracle"

    def score(self, idea, texts):
        return [0.9 if "inference" in text.lower() else -0.1 for text in texts]


class RankingTests(unittest.TestCase):
    def test_targets_and_stable_ties_against_labeled_pool(self):
        pool = json.loads(POOL.read_text(encoding="utf-8"))
        relevant = set(pool["relevant"])
        records = [Record(source="openalex", work_id=f"W{i}", title=title)
                   for i, title in enumerate(pool["distractors"] + pool["relevant"])]
        session = ResearchSession(id="s", idea=pool["topic"])
        for target in (20, 25, 30):
            request = DiscoveryRequest(session=session, job_id="j", target=target)
            ordered, excluded = rank(request, study_groups(records)[0], FixedRanker())
            reversed_order, _ = rank(request, study_groups(list(reversed(records)))[0], FixedRanker())
            self.assertEqual(ordered, reversed_order)
            self.assertEqual(len(ordered), target)
            self.assertEqual(sum(row.versions[0].title in relevant for row in ordered[:10]) / 10, 1.0)
            self.assertEqual(len(excluded), len(pool["distractors"]))
        for target in (19, 31):
            with self.assertRaises(ValueError):
                DiscoveryRequest(session=session, job_id="j", target=target)

    def test_identity_merges_linked_versions_and_flags_title_only(self):
        records = [
            Record(source="arxiv", work_id="2401.12345v1", title="Edge inference",
                   doi="10.48550/arXiv.2401.12345", arxiv_id="2401.12345v1"),
            Record(source="openalex", work_id="W1", title="Edge inference", doi="https://doi.org/10.1234/Test",
                   arxiv_id="2401.12345"),
            Record(source="core", work_id="42", title="Edge inference", doi="doi: 10.1234/test"),
            Record(source="openalex", work_id="W2", title="Edge inference", doi="10.5678/unrelated"),
        ]
        groups, ambiguous = study_groups(records + records)
        self.assertEqual(sorted(len(versions) for _, versions in groups), [1, 3])
        self.assertTrue(ambiguous)
        self.assertEqual(len({study_id for study_id, _ in groups}), 2)

    def test_exact_title_and_author_set_merge_unlinked_copies_but_nothing_looser(self):
        arxiv = Record(source="arxiv", work_id="2206.07269v2", title="Resource-Constrained Edge AI with Early Exit "
                       "Prediction", arxiv_id="2206.07269v2", authors=("Rongkang Dong", "Yuyi Mao", "Jun Zhang"))
        core = Record(source="core", work_id="391334378", title="Resource-constrained edge AI with early-exit "
                      "prediction", authors=("Mao, Yuyi", "Dong, Rongkang", "Zhang, Jun"))
        other_team = Record(source="core", work_id="9", title=arxiv.title, authors=("Lee, Ann", "Mao, Yuyi"))
        no_authors = Record(source="openalex", work_id="W9", title=arxiv.title)
        other_doi = Record(source="openalex", work_id="W8", title=arxiv.title, doi="10.1/a",
                           authors=("Dong, R.", "Mao, Y.", "Zhang, J."), arxiv_id="2301.00001")
        groups, ambiguous = study_groups([arxiv, core, other_team, no_authors, other_doi])
        sizes = sorted(sorted(item.version_id for item in versions) for _, versions in groups)
        self.assertIn(["arxiv:2206.07269v2", "core:391334378"], sizes)
        # Other authors, missing authors, or a conflicting arXiv id stay separate and flagged.
        self.assertEqual(len(groups), 4)
        flagged = {frozenset(pair) for pair in ambiguous}
        for version in ("core:9", "openalex:W9", "openalex:W8"):
            self.assertIn(frozenset(("arxiv:2206.07269v2", version)), flagged)
        # Input order does not change the grouping or the study IDs.
        reverse, _ = study_groups([other_doi, no_authors, other_team, core, arxiv])
        self.assertEqual(sorted(groups), sorted(reverse))

    def test_year_only_dates_keep_precision_and_unknown_language_is_explicit(self):
        record = Record(source="openalex", work_id="W1", title="Inference", published="2024")
        session = ResearchSession(id="s", idea="inference", date_from=date(2024, 6, 1))
        self.assertEqual(eligibility(record, DiscoveryRequest(session=session, job_id="j")),
                         "date_precision_insufficient")
        session = ResearchSession(id="s", idea="inference", date_from=date(2024, 1, 1))
        self.assertIsNone(eligibility(record, DiscoveryRequest(session=session, job_id="j")))
        self.assertEqual(eligibility(record, DiscoveryRequest(session=session, job_id="j", evaluation=True)),
                         "language_unverified")

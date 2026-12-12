import unittest

from research_gap.performance import batches, breakdown


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.times = dict(discovery=5, gaps=12, total=18)
        self.result = dict(session_id="s", job_id="j", stages=[
            dict(stage="index", seconds=8), dict(stage="verification", seconds=2)
        ])

    def test_nested_stages_and_missing_critic(self):
        rows = breakdown(self.times, self.result, None)
        self.assertEqual(sum(rows.values()), 18)
        self.assertEqual(rows["unattributed"], 3)
        self.assertEqual(rows["evidence_checks"], 2)
        self.assertNotIn("engine5", rows)

    def test_critic_requires_same_session_and_job(self):
        self.times.update(verify=10, total=28)
        self.assertEqual(breakdown(self.times, self.result, self.result)["engine5"], 10)
        for field in ("session_id", "job_id"):
            with self.assertRaises(ValueError):
                breakdown(self.times, self.result, {**self.result, field: "other"})

    def test_inconsistent_timing(self):
        for duration in (-1, float("nan"), 25):
            with self.assertRaises(ValueError):
                breakdown(dict(self.times, discovery=duration), self.result, None)

    def test_batches_stay_within_each_document(self):
        records = [("a", '{"quote":"text"}')] * 65 + [("b", '{"quote":"text"}')]
        self.assertEqual([len(batch) for batch in batches(records)], [64, 1, 1])

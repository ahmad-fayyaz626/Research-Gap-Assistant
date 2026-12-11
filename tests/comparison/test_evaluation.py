"""RC-T07: the evaluation harness (final plan §9.2).

The harness must compute its metrics correctly (checked against hand computation on small, planted
cases), must be able to fail (planted defects lower the right metric), must pass every merge gate on
the frozen fixtures, and must leave a real Engine 2 database untouched during the audit.
"""

from copy import deepcopy
from hashlib import sha256
import contextlib
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research_gap import comparison_evaluation as harness
from research_gap.comparison.engine import ComparisonEngine
from research_gap.jobs.contracts import JobIds

from .seed import load_dataset, scenario, seed_scenario

RESULTS = harness.ROOT / "evaluation" / "results" / "engine3-fixture-evaluation.json"


def stable(result: dict) -> dict:
    """The parts of a fixtures result that must not change between runs of one commit."""
    metrics = deepcopy(result["metrics"])
    metrics["layer_1_faithfulness"]["replay_determinism"].pop("parent_pythonhashseed")
    return {"gates": result["gates"], "metrics": metrics, "datasets": result["datasets"],
            "config_digest": result["config_digest"], "cases": result["cases"]}


class MetricArithmeticTests(unittest.TestCase):
    def test_precision_and_recall_by_hand(self):
        found = harness.precision_recall({"a", "b", "c"}, {"b", "c", "d", "e"})
        self.assertEqual((found["true_positives"], found["precision"], found["recall"]), (2, 2 / 3, 1 / 2))

    def test_empty_sides_are_vacuously_perfect_but_counted(self):
        self.assertEqual(harness.precision_recall(set(), set()),
                         {"emitted": 0, "expected": 0, "true_positives": 0, "precision": 1.0, "recall": 1.0})
        self.assertEqual(harness.precision_recall(set(), {"x"})["recall"], 0.0)
        self.assertEqual(harness.precision_recall({"x"}, set())["precision"], 0.0)

    def test_literal_anchoring_is_whole_phrase(self):
        self.assertTrue(harness.literally_anchored("Raspberry Pi 4", "latency on a Raspberry Pi 4."))
        self.assertTrue(harness.literally_anchored("ResNet-50", "a ResNet‑50 backbone"))
        self.assertFalse(harness.literally_anchored("Raspberry Pi 4", "a Raspberry Pi 400 board"))
        self.assertFalse(harness.literally_anchored("BERT", "BERTology"))
        self.assertFalse(harness.literally_anchored("", "anything"))


class ScoreCaseTests(unittest.TestCase):
    """The edge-latency `expanded-v2` case, scored as built and with planted differences."""

    @classmethod
    def setUpClass(cls):
        seed, direct = harness.fixture_loaders()
        cls.case = next(item for item in harness.direct_cases(seed, direct)
                        if item.case_id == "edge-latency-comparison-v1:expanded-v2/direct")
        cls.engine = ComparisonEngine()
        cls.snapshot = cls.engine.assemble(cls.case.data)
        frozen = load_dataset("edge-latency-comparison-v1")["expected"]
        cls.edge_count = len(frozen["starting-v1"]["edges"]) + len(frozen["expanded-v2"]["edges_in_addition_to_starting_v1"])

    def score(self, case=None, snapshot=None):
        return harness.score_case(case or self.case, snapshot or self.snapshot, self.engine.table)

    def with_expected(self, **changes):
        case = deepcopy(self.case)
        case.expected.update(changes)
        return case

    def test_the_built_case_scores_perfectly_with_hand_counted_totals(self):
        result = self.score()
        self.assertEqual(result["invariant_violations"], [])
        self.assertEqual((result["matrix"]["cells"], result["matrix"]["status_correct"], result["matrix"]["cells_exact"]),
                         (18, 18, 18))  # 3 studies x 6 fields
        self.assertEqual((result["edges"]["emitted"], result["edges"]["expected"], result["edges"]["true_positives"]),
                         (self.edge_count, self.edge_count, self.edge_count))
        self.assertTrue(result["support_counts_exact"] and result["conflicts_exact"] and result["nodes_exact"])
        self.assertEqual(len(result["conflict_pairs"]["emitted"]), 1)

    def test_a_swapped_expected_edge_gives_hand_computed_precision_and_recall(self):
        edges = list(self.case.expected["edges"])
        dropped = edges.pop(0)
        bogus = ("reports", "study:benchmark", "metric:not-there", "nobody", "supported", "benchmark-v2", ("ev",))
        result = self.score(self.with_expected(edges=edges + [bogus]))["edges"]
        n = self.edge_count
        self.assertEqual((result["true_positives"], result["precision"], result["recall"]),
                         (n - 1, (n - 1) / n, (n - 1) / n))
        self.assertEqual((result["missed"], result["unexpected"]), ([list(bogus)], [list(dropped)]))

    def test_a_changed_expected_status_is_one_off_diagonal_cell(self):
        rows = deepcopy(self.case.expected["rows"])
        rows["desktop"]["cells"]["datasets"]["status"] = "insufficient_evidence"
        result = self.score(self.with_expected(rows=rows))
        self.assertEqual((result["matrix"]["status_correct"], result["matrix"]["cells_exact"]), (17, 17))
        self.assertEqual(result["matrix"]["misses"], ["desktop.datasets"])
        self.assertEqual(result["confusion"][("insufficient_evidence", "unreported")], 1)

    def test_a_missing_conflict_lowers_recall_and_breaks_exactness(self):
        result = self.score(snapshot=self.snapshot.model_copy(update={"conflicts": ()}))
        self.assertFalse(result["conflicts_exact"])
        pairs = result["conflict_pairs"]
        self.assertEqual((len(pairs["emitted"]), len(pairs["expected"])), (0, 1))

    def test_a_corrupted_count_is_reported_as_an_invariant_violation(self):
        corrupted = self.snapshot.model_copy(update={"support_counts": self.snapshot.support_counts[1:]})
        result = self.score(snapshot=corrupted)
        self.assertIn("INV-05:support_counts_differ", result["invariant_violations"])
        self.assertFalse(result["support_counts_exact"])

    def test_an_unexpected_label_breaks_label_exactness(self):
        labels = list(self.case.expected["labels"])[1:]
        result = self.score(self.with_expected(labels=labels))
        self.assertFalse(result["labels_exact"])
        self.assertEqual((result["entity_labels"]["emitted"], result["entity_labels"]["anchored_and_expected"]),
                         (len(labels) + 1, len(labels)))


class NormalizationMetricTests(unittest.TestCase):
    def test_metrics_equal_the_frozen_summary(self):
        dataset = load_dataset("engine3-normalization-labels-v1")
        found = harness.normalization_metrics(dataset)
        summary = dataset["summary"]
        self.assertEqual((found["pairs"], found["same_true"], found["same_false"], found["merges"]),
                         (summary["pairs"], summary["same_true"], summary["same_false"], summary["v1_merges_expected"]))
        self.assertEqual((found["merge_precision"], found["merge_recall"], found["merge_recall_alias_covered"]),
                         (summary["expected_merge_precision"], summary["expected_merge_recall"],
                          summary["expected_merge_recall_alias_covered"]))
        self.assertEqual(len(found["known_under_merges"]), summary["known_under_merges"])
        self.assertEqual((found["false_merges"], found["guard_case_failures"]), ([], []))

    def test_a_false_merge_is_caught(self):
        dataset = deepcopy(load_dataset("engine3-normalization-labels-v1"))
        negative = next(pair for pair in dataset["pairs"] if not pair["same"])
        negative["b"] = negative["a"]  # the pair now merges, but is still labelled "not the same"
        found = harness.normalization_metrics(dataset)
        self.assertEqual(found["false_merges"], [negative["id"]])
        self.assertLess(found["merge_precision"], 1.0)


class GapAggregationMetricTests(unittest.TestCase):
    def test_every_frozen_aggregation_case_is_scored(self):
        self.assertEqual(harness.aggregation_metrics(load_dataset("engine3-scenarios-v1")), {"checked": 9, "wrong": []})

    def test_a_wrong_aggregation_rule_is_caught(self):
        # "one verified study is enough" breaks R9: a gap resting on one study must stay tentative.
        with patch.object(harness, "aggregate_gap_support", lambda checks: "established"):
            found = harness.aggregation_metrics(load_dataset("engine3-scenarios-v1"))
        self.assertIn("ga02", found["wrong"])


class FixtureSuiteTests(unittest.TestCase):
    """The whole fixtures suite, through its command line, including the subprocess determinism run."""

    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.output = Path(cls.directory.name) / "fixtures.json"
        with contextlib.redirect_stdout(io.StringIO()):
            cls.code = harness.main(["--suite", "fixtures", "--output", str(cls.output)])
        cls.result = json.loads(cls.output.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_every_merge_gate_passes(self):
        failed = [name for name, item in self.result["gates"].items() if not item["passed"]]
        self.assertEqual((self.code, failed, self.result["all_gates_passed"]), (0, [], True))
        self.assertEqual(len(self.result["gates"]), 17)

    def test_every_case_is_scored(self):
        self.assertEqual(self.result["cases"], {"total": 31, "edge_latency_corpora": 2, "scenarios": 23,
                                                "direct": 17, "engine2_seed": 14})
        self.assertEqual(self.result["metrics"]["layer_2_golden_accuracy"]["gap_checks"]["checked"], 14)
        self.assertEqual(self.result["metrics"]["layer_2_golden_accuracy"]["gap_aggregation"], {"checked": 9, "wrong": []})

    def test_known_limits_are_reported_not_hidden(self):
        conflicts = self.result["metrics"]["layer_3_component_accuracy"]["conflicts"]
        self.assertEqual(conflicts["misses"], [{"case": "sc18-median-latency-recall-limit/direct",
                                                "kind": "coverage_contrast",
                                                "claims": ["sc18-negative", "sc18-positive"]}])
        self.assertLess(conflicts["recall_against_ground_truth"], 1.0)
        normalization = self.result["metrics"]["layer_3_component_accuracy"]["normalization"]
        self.assertEqual(len(normalization["known_under_merges"]), 9)

    def test_dataset_hashes_are_recorded(self):
        for name, item in self.result["datasets"].items():
            raw = (harness.DATASETS / f"{name}.json").read_bytes()
            self.assertEqual(item["sha256"], sha256(raw).hexdigest())

    def test_the_committed_results_match_a_fresh_run(self):
        committed = json.loads(RESULTS.read_text(encoding="utf-8"))
        self.assertEqual(stable(committed), stable(self.result))

    def test_existing_output_is_never_overwritten(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            harness.main(["--suite", "fixtures", "--output", str(self.output)])
        self.assertEqual(raised.exception.code, 2)


class RealAuditTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.job = seed_scenario(Path(directory.name) / "jobs.sqlite", scenario("sc13-different-conditions"))

    def audit(self):
        with patch("research_gap.comparison.__main__.locked_index_config_key", return_value=self.job.index_config_key):
            return harness.run_real_audit(self.job.database, self.job.ids, self.job.corpus_id)

    def test_the_audit_builds_on_a_copy_and_leaves_the_source_untouched(self):
        before = sha256(self.job.database.read_bytes()).hexdigest()
        result = self.audit()
        self.assertEqual(sha256(self.job.database.read_bytes()).hexdigest(), before)
        with contextlib.closing(sqlite3.connect(self.job.database)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn("comparison_snapshots", tables)
        self.assertTrue(result["source_database_unchanged"])
        self.assertEqual((result["invariant_violations"], result["replayed"], result["edges"]), ([], False, 4))

    def test_every_edge_is_listed_for_review_with_its_evidence(self):
        result = self.audit()
        items = result["edge_review"]["items"]
        self.assertFalse(result["edge_review"]["sampled"])
        self.assertEqual(len(items), result["edges"])
        for item in items:
            self.assertTrue(item["evidence"] and all(entry["quote"] for entry in item["evidence"]))
            self.assertEqual((item["reviewer"], item["label"], item["attribution"]), (None, None, None))

    def test_output_must_go_under_dot_local(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as outside, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            harness.main(["--suite", "real-audit", "--database", str(self.job.database),
                          "--session-id", self.job.ids.session_id, "--job-id", self.job.ids.job_id,
                          "--corpus-id", self.job.corpus_id, "--output", str(Path(outside) / "audit.json")])
        self.assertEqual(raised.exception.code, 2)

    def test_scope_must_match_the_database(self):
        other = JobIds(session_id="no-such-session", job_id=self.job.ids.job_id)
        with patch("research_gap.comparison.__main__.locked_index_config_key", return_value=self.job.index_config_key):
            with self.assertRaises(ValueError):
                harness.run_real_audit(self.job.database, other, self.job.corpus_id)


if __name__ == "__main__":
    unittest.main()

"""RC-T06: gap-check routing and distinct-study aggregation (final plan §7.6, R9, R14, R15)."""

import unittest

from research_gap.comparison.contracts import GapCheck
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.gaps import aggregate_gap_support, gap_check

from .direct import direct_input, edge_latency_input
from .seed import engine2_version, load_dataset, seeded_inputs


def snapshot_for(spec, loader):
    if loader == "engine2_seed":
        return ComparisonEngine().assemble(seeded_inputs()[spec["id"]][1]), engine2_version
    return ComparisonEngine().assemble(direct_input(spec)), (lambda version: version)


class GoldenGapCheckTests(unittest.TestCase):
    def test_every_frozen_gap_check(self):
        checked = 0
        for spec in load_dataset("engine3-scenarios-v2")["scenarios"]:
            for loader in spec["loaders"]:
                snapshot, mapping = snapshot_for(spec, loader)
                for item in spec["expected"].get("gap_checks", ()):
                    with self.subTest(scenario=spec["id"], loader=loader, check=item):
                        result = gap_check(snapshot, item["study_id"], mapping(item["version_id"]),
                                           tuple(item["fields"]), item["kind"])
                        self.assertEqual((result.strength, result.validator), (item["strength"], item["validator"]))
                        if "reason_contains" in item:
                            self.assertIn(item["reason_contains"], result.reason)
                        else:
                            self.assertEqual(result.reason, item.get("reason"))
                        checked += 1
        self.assertEqual(checked, 20)

    def test_frozen_aggregation_cases(self):
        for case in load_dataset("engine3-scenarios-v2")["gap_aggregation_cases"]:
            checks = [GapCheck(study_id=study, version_id=version, fields=("findings",), kind="hypothesis",
                               strength=strength,
                               validator="paper_handoff" if strength in {"verified_basis", "tentative"} else None,
                               reason=None if strength in {"verified_basis", "tentative"} else "fixture")
                      for study, version, strength in case["checks"]]
            with self.subTest(case=case["id"]):
                self.assertEqual(aggregate_gap_support(checks), case["expected"])


class RoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.edge = ComparisonEngine().assemble(edge_latency_input("expanded-v2"))
        spec = next(item for item in load_dataset("engine3-scenarios-v2")["scenarios"] if item["id"].startswith("sc07"))
        cls.integrity = ComparisonEngine().assemble(seeded_inputs()[spec["id"]][1])

    def test_acquired_version_is_not_handoff_validated_and_cannot_establish(self):
        acquired = gap_check(self.edge, "benchmark", "benchmark-v1", ("metrics",), "hypothesis")
        self.assertEqual((acquired.strength, acquired.validator, acquired.reason),
                         ("not_handoff_validated", None, "acquired_version_has_no_paper_handoff"))
        verified = GapCheck(study_id="other", version_id="o-v1", fields=("metrics",), kind="hypothesis",
                            strength="verified_basis", validator="paper_handoff")
        self.assertEqual(aggregate_gap_support([verified, acquired]), "tentative")

    def test_scoped_absence_on_an_acquired_version_needs_its_own_unchallenged_negative(self):
        result = gap_check(self.edge, "benchmark", "benchmark-v1", ("metrics",), "scoped_absence")
        self.assertEqual(result.strength, "not_handoff_validated")
        rejected = gap_check(self.edge, "desktop", "desktop-v1", ("metrics",), "scoped_absence")
        self.assertEqual((rejected.strength, rejected.reason),
                         ("rejected", "no_unchallenged_verified_explicit_negative:metrics"))

    def test_universal_absence_is_always_rejected(self):
        for study, version in (("benchmark", "benchmark-v1"), ("benchmark", "benchmark-v2")):
            with self.subTest(version=version):
                result = gap_check(self.edge, study, version, ("metrics",), "universal_absence")
                self.assertEqual(result.strength, "rejected")
                self.assertIn("universal absence", result.reason)

    def test_scored_version_without_a_handoff_is_not_validated(self):
        result = gap_check(self.edge, "benchmark", "benchmark-v2", ("metrics",), "hypothesis")
        self.assertEqual((result.strength, result.reason), ("not_handoff_validated", "scored_version_has_no_paper_handoff"))

    def test_handoff_result_passes_through_unless_a_field_is_disputed(self):
        version = engine2_version("integrity-v1")
        self.assertEqual(gap_check(self.integrity, "integrity", version, ("metrics",), "hypothesis").strength,
                         "verified_basis")
        disputed = gap_check(self.integrity, "integrity", version, ("metrics", "methods"), "hypothesis")
        self.assertEqual((disputed.strength, disputed.validator, disputed.reason),
                         ("rejected", "paper_handoff", "handoff_discrepancy:methods"))

    def test_claims_are_taken_from_the_requested_version_only(self):
        # sc02: quantnet-v1 has a verified methods claim; quantnet-v2 does not.
        spec = next(item for item in load_dataset("engine3-scenarios-v2")["scenarios"] if item["id"].startswith("sc02"))
        snapshot = ComparisonEngine().assemble(direct_input(spec))
        result = gap_check(snapshot, "quantnet", "quantnet-v2", ("methods",), "hypothesis")
        self.assertEqual((result.strength, result.reason), ("rejected", "no_verified_claim_in_version:methods"))

    def test_challenged_negative_never_supports_scoped_absence_without_a_handoff(self):
        # sc09 without its handoff: Engine 3's own checks must still refuse the challenged negative.
        spec = next(item for item in load_dataset("engine3-scenarios-v2")["scenarios"] if item["id"].startswith("sc09"))
        snapshot = ComparisonEngine().assemble(seeded_inputs()[spec["id"]][1]).model_copy(update={"handoffs": ()})
        version = engine2_version("energy-v1")
        self.assertTrue(any(item.challenged for row in snapshot.matrix.rows for item in row.cells["metrics"].claims))
        result = gap_check(snapshot, "energy", version, ("metrics",), "scoped_absence")
        self.assertEqual((result.strength, result.reason),
                         ("rejected", "no_unchallenged_verified_explicit_negative:metrics"))
        self.assertEqual(gap_check(snapshot, "energy", version, ("metrics",), "hypothesis").strength,
                         "not_handoff_validated")

    def test_unknown_study_or_version_raises(self):
        for study, version in (("missing", "benchmark-v1"), ("benchmark", "missing")):
            with self.subTest(study=study, version=version), self.assertRaises(ValueError):
                gap_check(self.edge, study, version, ("metrics",), "hypothesis")


class AggregationTests(unittest.TestCase):
    def check(self, study, strength, version="v1"):
        validated = strength in {"verified_basis", "tentative"}
        return GapCheck(study_id=study, version_id=version, fields=("findings",), kind="hypothesis",
                        strength=strength, validator="paper_handoff" if validated else None,
                        reason=None if validated else "fixture")

    def test_two_versions_of_one_study_count_once(self):
        self.assertEqual(aggregate_gap_support([self.check("s", "verified_basis"),
                                                self.check("s", "verified_basis", "v2")]), "tentative")
        self.assertEqual(aggregate_gap_support([self.check("s", "verified_basis"),
                                                self.check("t", "verified_basis")]), "established")

    def test_only_rejected_contributors_are_insufficient(self):
        self.assertEqual(aggregate_gap_support([self.check("s", "rejected"), self.check("t", "rejected")]),
                         "insufficient")
        self.assertEqual(aggregate_gap_support([]), "insufficient")


if __name__ == "__main__":
    unittest.main()

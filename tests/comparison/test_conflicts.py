"""RC-T05: conflict pairs (final plan §7.5).

Golden tests compare every emitted pair against the frozen expectations of
`edge-latency-comparison-v1` (0 pairs for `starting-v1`, exactly one `coverage_contrast` for
`expanded-v2`) and all 23 scenarios through every listed loader. Unit tests pin each pairing rule.
"""

import unittest

from research_gap.comparison.aliases import ALIAS_TABLE
from research_gap.comparison.conflicts import detect_conflicts
from research_gap.comparison.contracts import ComparisonInput, NormalizedLabel, StudyInput, VersionInput
from research_gap.comparison.graph import label_claims
from research_gap.comparison.matrix import build_matrix

from .builders import claim, span
from .direct import direct_input, edge_latency_input
from .seed import engine2_version, load_dataset, seeded_inputs

FIELDS = ("kind", "dimension", "normalized_context", "study_a", "version_a", "claim_a", "evidence_a", "study_b",
          "version_b", "claim_b", "evidence_b", "contradiction_asserted", "requires_review", "context_complete")


def conflicts_for(data: ComparisonInput):
    labels = label_claims(data, ALIAS_TABLE).labels
    return detect_conflicts(data, build_matrix(data, labels), labels)


def actual(pair) -> dict:
    values = pair.model_dump(mode="json")
    return {key: values[key] for key in FIELDS}


def expected(raw: dict, map_version) -> dict:
    values = {key: raw[key] for key in FIELDS}
    values["version_a"], values["version_b"] = map_version(raw["version_a"]), map_version(raw["version_b"])
    return values


def same(version: str) -> str:
    return version


class GoldenConflictTests(unittest.TestCase):
    maxDiff = None

    def test_starting_corpus_has_no_pair(self):
        self.assertEqual(conflicts_for(edge_latency_input("starting-v1")), ())

    def test_expanded_corpus_has_exactly_one_coverage_contrast(self):
        pairs = conflicts_for(edge_latency_input("expanded-v2"))
        frozen = load_dataset("edge-latency-comparison-v1")["expected"]["expanded-v2"]["conflicts"]
        self.assertEqual([actual(item) for item in pairs], [expected(item, same) for item in frozen])
        pair = pairs[0]
        self.assertEqual((pair.version_a, pair.evidence_a, pair.version_b, pair.evidence_b),
                         ("benchmark-v2", ("reported-limitation",), "followup-v1", ("known-counterexample",)))
        self.assertFalse(pair.contradiction_asserted)
        self.assertIn("not asserted to contradict", pair.reason)

    def test_every_scenario_through_every_listed_loader(self):
        seeded = seeded_inputs()
        scenarios = load_dataset("engine3-scenarios-v2")["scenarios"]
        runs = 0
        for spec in scenarios:
            for loader in spec["loaders"]:
                with self.subTest(scenario=spec["id"], loader=loader):
                    data, mapping = ((seeded[spec["id"]][1], engine2_version) if loader == "engine2_seed"
                                     else (direct_input(spec), same))
                    pairs = conflicts_for(data)
                    self.assertEqual(sorted((actual(item) for item in pairs), key=lambda item: item["claim_a"]),
                                     sorted((expected(item, mapping) for item in spec["expected"]["conflicts"]),
                                            key=lambda item: item["claim_a"]))
                    emitted = {(item.kind, item.claim_a, item.claim_b) for item in pairs}
                    for miss in spec["expected"].get("known_recall_misses", ()):
                        if miss["kind"] in {"coverage_contrast", "finding_polarity_opposition"}:
                            self.assertNotIn((miss["kind"], miss["claim_a"], miss["claim_b"]), emitted)
                    runs += 1
        self.assertEqual(runs, sum(len(spec["loaders"]) for spec in scenarios))

    def test_median_inference_latency_vs_latency_gives_no_pair(self):
        spec = next(item for item in load_dataset("engine3-scenarios-v2")["scenarios"] if item["id"].startswith("sc18"))
        self.assertEqual(conflicts_for(direct_input(spec)), ())


# --- small synthetic inputs ----------------------------------------------------------------------

def version(study: str, version_id: str | None = None, roles=("acquired", "scored"), **values) -> VersionInput:
    version_id = version_id or f"{study}-v1"
    return VersionInput(version_id=version_id, roles=roles, kind=values.get("kind", "published"),
                        peer_reviewed=values.get("peer_reviewed", True), document_id=f"doc-{version_id}",
                        availability="full_text", parsing="parsed")


def make(claim_id, study, *, field="metrics", polarity="supported", version_id=None, origin="strategy_C",
         value=None, tier="verified", tier_reasons=()):
    version_id = version_id or f"{study}-v1"
    cited = (span(f"ev-{claim_id}", study=study, version=version_id, document=f"doc-{version_id}"),)
    return claim(claim_id, study=study, version=version_id, document=f"doc-{version_id}", field=field, origin=origin,
                 polarity=None if origin == "on_demand" else polarity, citations=cited, tier=tier,
                 tier_reasons=tier_reasons, value=value or f"value of {claim_id}")


def labels_of(item, **dimensions) -> list[NormalizedLabel]:
    """`metric=("latency",), condition=("raspberry pi 4",)`: canonical values per dimension."""
    return [NormalizedLabel(label_id=f"label-{item.claim_id}-{dimension}-{value}", raw=value, canonical=value,
                            dimension=dimension, rule="deterministic", anchor_claim_id=item.claim_id,
                            anchor_evidence_id=item.citations[0].evidence_id)
            for dimension, values in dimensions.items() for value in values]


def run(*studies, labels=()):
    documents = sorted({item.document_id for study in studies for item in study.versions})
    data = ComparisonInput(session_id="session", job_id="job", corpus_id="corpus", document_ids=tuple(documents),
                           index_config_key="key", studies=studies, input_digest="digest")
    return detect_conflicts(data, build_matrix(data, labels), labels)


def study(study_id, *claims, versions=None, ambiguous=()):
    return StudyInput(study_id=study_id, versions=versions or (version(study_id),), claims=claims,
                      ambiguous_with=ambiguous)


PI = dict(metric=("latency",), condition=("raspberry pi 4",))


class CoverageContrastTests(unittest.TestCase):
    def pair(self, negative_labels, positive_labels, *, negative_field="metrics", positive_field="metrics"):
        negative = make("n", "a", field=negative_field, polarity="explicit_negative")
        positive = make("p", "b", field=positive_field)
        return run(study("a", negative), study("b", positive),
                   labels=labels_of(negative, **negative_labels) + labels_of(positive, **positive_labels))

    def test_shared_metric_and_condition_pair_with_complete_context(self):
        (pair,) = self.pair(PI, PI)
        self.assertEqual((pair.kind, pair.dimension, pair.normalized_context, pair.study_a, pair.study_b,
                          pair.requires_review, pair.context_complete, pair.contradiction_asserted),
                         ("coverage_contrast", "metric", ("condition:raspberry pi 4", "metric:latency"), "a", "b",
                          False, True, False))

    def test_a_negative_condition_must_be_shared(self):
        self.assertEqual(self.pair(dict(metric=("latency",), condition=("jetson nano",)), PI), ())
        self.assertEqual(self.pair(dict(metric=("latency",), condition=("jetson nano",)),
                                   dict(metric=("latency",))), ())

    def test_context_is_the_intersection_of_both_label_sets(self):
        (pair,) = self.pair(dict(PI, dataset=("coco",)),
                            dict(metric=("latency", "throughput"), condition=("raspberry pi 4", "jetson nano"),
                                 dataset=("coco",), method=("pruning",)))
        self.assertEqual(pair.normalized_context,
                         ("condition:raspberry pi 4", "dataset:coco", "metric:latency"))

    def test_a_negative_without_condition_pairs_but_context_is_incomplete(self):
        (pair,) = self.pair(dict(metric=("latency",)), PI)
        self.assertFalse(pair.context_complete)
        self.assertEqual(pair.normalized_context, ("metric:latency",))

    def test_different_benchmarks_give_no_pair(self):
        self.assertEqual(self.pair(dict(metric=("latency",), dataset=("coco",)),
                                   dict(metric=("latency",), dataset=("imagenet",))), ())

    def test_context_complete_needs_both_or_neither_dataset(self):
        (one,) = self.pair(dict(PI, dataset=("coco",)), PI)
        (both,) = self.pair(dict(PI, dataset=("coco",)), dict(PI, dataset=("coco",)))
        self.assertEqual((one.context_complete, both.context_complete), (False, True))

    def test_the_shared_dimension_must_be_the_negative_fields(self):
        self.assertEqual(self.pair(dict(metric=("latency",), method=("pruning",)), dict(method=("pruning",))), ())
        (pair,) = self.pair(dict(method=("pruning",)), dict(method=("pruning",)), negative_field="methods")
        self.assertEqual(pair.dimension, "method")

    def test_limitations_share_any_entity_dimension(self):
        (pair,) = self.pair(dict(dataset=("imagenet",)), dict(dataset=("imagenet",)), negative_field="limitations")
        self.assertEqual(pair.dimension, "dataset")
        self.assertEqual(self.pair(dict(condition=("raspberry pi 4",)), PI, negative_field="limitations"), ())

    def test_a_findings_negative_is_not_a_coverage_contrast(self):
        self.assertEqual(self.pair(PI, PI, negative_field="findings"), ())

    def test_no_pair_without_a_shared_label(self):
        self.assertEqual(self.pair(dict(metric=("median inference latency",)), dict(metric=("latency",))), ())


class FindingOppositionTests(unittest.TestCase):
    def test_opposite_findings_on_a_shared_metric_require_review(self):
        negative = make("n", "a", field="findings", polarity="explicit_negative")
        positive = make("p", "b", field="findings")
        (pair,) = run(study("a", negative), study("b", positive),
                      labels=labels_of(negative, **PI) + labels_of(positive, **PI))
        self.assertEqual((pair.kind, pair.dimension, pair.requires_review, pair.study_a, pair.context_complete),
                         ("finding_polarity_opposition", "metric", True, "a", True))

    def test_stated_conditions_and_datasets_must_be_shared(self):
        for extra in (dict(condition=("jetson nano",)), dict(dataset=("coco",))):
            with self.subTest(extra=extra):
                negative = make("n", "a", field="findings", polarity="explicit_negative")
                positive = make("p", "b", field="findings")
                other = dict(metric=("latency",), condition=("raspberry pi 4",), dataset=("imagenet",))
                self.assertEqual(run(study("a", negative), study("b", positive),
                                     labels=labels_of(negative, **dict(dict(metric=("latency",)), **extra))
                                     + labels_of(positive, **other)), ())

    def test_findings_need_a_shared_metric(self):
        negative = make("n", "a", field="findings", polarity="explicit_negative")
        positive = make("p", "b", field="findings")
        self.assertEqual(run(study("a", negative), study("b", positive),
                             labels=labels_of(negative, dataset=("coco",)) + labels_of(positive, dataset=("coco",))),
                         ())


class EligibilityTests(unittest.TestCase):
    def test_no_pair_within_one_study_even_across_versions(self):
        versions = (version("a", "a-v1", ("acquired",), kind="preprint", peer_reviewed=None), version("a", "a-v2"))
        negative = make("n", "a", polarity="explicit_negative", version_id="a-v2")
        positive = make("p", "a", version_id="a-v1")
        self.assertEqual(run(study("a", negative, positive, versions=versions),
                             labels=labels_of(negative, **PI) + labels_of(positive, **PI)), ())

    def test_a_duplicate_is_represented_by_its_primary(self):
        versions = (version("a", "a-v1", ("acquired",), kind="preprint", peer_reviewed=None), version("a", "a-v2"))
        primary = make("n2", "a", polarity="explicit_negative", version_id="a-v2", value="Latency was not reported.")
        duplicate = make("n1", "a", polarity="explicit_negative", version_id="a-v1", value="Latency was not reported.")
        positive = make("p", "b")
        pairs = run(study("a", primary, duplicate, versions=versions), study("b", positive),
                    labels=labels_of(primary, **PI) + labels_of(duplicate, **PI) + labels_of(positive, **PI))
        self.assertEqual([(item.claim_a, item.version_a) for item in pairs], [("n2", "a-v2")])

    def test_unverified_on_demand_and_challenged_claims_are_never_sides(self):
        positive = make("p", "b")
        weak = make("w", "a", polarity="explicit_negative", tier="unverified", tier_reasons=("verdict_insufficient",))
        challenged = make("c", "c", polarity="explicit_negative", value="Latency was not reported.")
        answer = make("od", "c", origin="on_demand", value="Latency was 12 ms.")
        on_demand_negative_side = make("od2", "d", origin="on_demand")
        labels = labels_of(positive, **PI) + labels_of(challenged, **PI) + labels_of(answer, **PI) + labels_of(
            on_demand_negative_side, **PI)
        self.assertEqual(run(study("a", weak), study("b", positive), study("c", challenged, answer),
                             study("d", on_demand_negative_side), labels=labels), ())
        # The detector's own gate: even when handed labels for ineligible claims, it pairs none.
        clean = make("clean", "e", polarity="explicit_negative")
        studies = (study("a", weak), study("b", positive), study("c", challenged, answer),
                   study("d", on_demand_negative_side), study("e", clean))
        documents = sorted({item.document_id for entry in studies for item in entry.versions})
        data = ComparisonInput(session_id="session", job_id="job", corpus_id="corpus", document_ids=tuple(documents),
                               index_config_key="key", studies=studies, input_digest="digest")
        everything = labels_of(clean, **PI) + labels_of(weak, **PI) + labels + labels_of(
            make("w2", "a", tier="unverified", tier_reasons=("verdict_insufficient",)), **PI)
        verified_only = [item for item in everything if item.anchor_claim_id in {"clean", "p", "c", "od", "od2"}]
        pairs = detect_conflicts(data, build_matrix(data, verified_only), everything)
        self.assertEqual([(item.claim_a, item.claim_b) for item in pairs], [("clean", "p")])

    def test_ambiguous_studies_pair_only_with_review(self):
        negative = make("n", "a", polarity="explicit_negative")
        positive = make("p", "b")
        (pair,) = run(study("a", negative, ambiguous=("b",)), study("b", positive, ambiguous=("a",)),
                      labels=labels_of(negative, **PI) + labels_of(positive, **PI))
        self.assertTrue(pair.requires_review)
        self.assertIn("ambiguous match", pair.reason)

    def test_pairs_are_deduplicated_sorted_and_stable(self):
        negatives = [make(f"n{index}", f"a{index}", polarity="explicit_negative") for index in range(3)]
        positives = [make(f"p{index}", f"b{index}") for index in range(2)]
        labels = [label for item in negatives + positives for label in labels_of(item, **PI)]
        studies = [study(item.study_id, item) for item in negatives + positives]
        first = run(*studies, labels=labels)
        self.assertEqual(len(first), 6)
        self.assertEqual([item.conflict_id for item in first], sorted({item.conflict_id for item in first}))
        self.assertEqual(run(*reversed(studies), labels=list(reversed(labels))), first)


if __name__ == "__main__":
    unittest.main()

import json
import unittest
from pathlib import Path
from unittest import mock

from research_gap.comparison.aliases import (
    ALIAS_TABLE, ALIAS_TABLE_DIGEST, ALIAS_TABLE_V1, AliasEntry, AliasTableError, load_alias_table)
from research_gap.comparison.contracts import CitedSpan, ClaimRecord
from research_gap.comparison.normalizer import (
    AliasProposal, DisabledNormalizer, anchored_labels, bounded_occurrence, canonical_key, normalize,
    numeric_guard, review_proposals)
from research_gap.understanding.claim_support import ClauseSpan, ClauseSupport
from research_gap.understanding.strategy_contracts import Qualifier

from .seed import direct_strategy_claims, load_dataset, seeded_inputs

ROOT = Path(__file__).resolve().parents[2]
LABELS = json.loads((ROOT / "evaluation/datasets/engine3-normalization-labels-v1.json").read_text(encoding="utf-8"))
PINNED_ALIAS_DIGEST = "6f9da3b590818216bf634845d39544c2447523fcb86e2305cdf22aa8e6a9d0b7"


def entry(item: dict) -> AliasEntry:
    return AliasEntry(entry_id=item["entry_id"], dimension=item["dimension"], canonical=item["canonical"],
                      aliases=tuple(item["aliases"]), rationale=item.get("rationale", ""))


def merged(pair: dict) -> bool:
    return (normalize(pair["a"], pair["dimension"], ALIAS_TABLE).canonical
            == normalize(pair["b"], pair["dimension"], ALIAS_TABLE).canonical)


class CanonicalKeyTests(unittest.TestCase):
    def test_formatting_variants_share_a_key(self):
        for raw in ("ResNet-50", "ResNet 50", "resnet50", "ResNet‑50", "ResNet–50", "“ResNet-50”",
                    "(ResNet-50)", "ＲｅｓＮｅｔ－５０", "  ResNet-50.  "):
            with self.subTest(raw=raw):
                self.assertEqual(canonical_key(raw), "resnet 50")
        self.assertEqual(canonical_key("ResNet-101"), "resnet 101")

    def test_r4_token_rules(self):
        cases = {
            "SNR -5": "snr -5",                 # a sign after a space belongs to the number
            "−20 °C": "-20 c",           # the minus sign is mapped and kept
            "10-20": "10 20",                   # a range dash is not a sign
            "learning rate 1E-5": "learning rate 1e-5",
            "lr 1e+5": "lr 1e+5",
            "mAP@.5": "map .5",                 # a leading decimal is kept as written
            "mAP@0.5:0.95": "map 0.5 0.95",
            "v1.2.3": "v 1.2.3",
            "ViT-B/16": "vit b 16",             # '/' between a letter and a digit separates
            "1/2": "1 / 2",                     # '/' between two digits is a token
            "8×A100": "8 a 100",
            "4×8": "4 × 8",
            "batch size ≤ 8": "batch size ≤ 8",
            "±0.5": "± 0.5",
            "accuracy (%)": "accuracy %",
            "Raspberry Pi 3B+": "raspberry pi 3 b +",
            "C#": "c #",
            "": "",
            "--": "",
        }
        for raw, key in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(canonical_key(raw), key)

    def test_superscript_digits_never_fuse_with_their_neighbours(self):
        # NFKC alone would turn "10³" into "103"; the digit is kept as its own token instead.
        self.assertEqual(canonical_key("10³ iterations"), "10 3 iterations")
        self.assertNotEqual(canonical_key("10³ iterations"), canonical_key("103 iterations"))
        self.assertEqual(canonical_key("H₂O"), "h 2 o")

    def test_every_digit_is_kept(self):
        for pair in LABELS["pairs"]:
            for raw in (pair["a"], pair["b"]):
                with self.subTest(raw=raw):
                    digits = [char for char in canonical_key(raw) if char.isdigit()]
                    expected = [char for char in __import__("unicodedata").normalize("NFKC", raw) if char.isdigit()]
                    self.assertEqual(digits, expected)

    def test_dataset_keys_match_exactly(self):
        for pair in LABELS["pairs"]:
            with self.subTest(pair=pair["id"]):
                self.assertEqual([canonical_key(pair["a"]), canonical_key(pair["b"])], pair["canonical_key"])
                self.assertEqual([normalize(pair["a"], pair["dimension"], ALIAS_TABLE).canonical,
                                  normalize(pair["b"], pair["dimension"], ALIAS_TABLE).canonical], pair["normalized"])


class LabeledPairTests(unittest.TestCase):
    def test_every_hard_negative_stays_distinct(self):
        negatives = [pair for pair in LABELS["pairs"] if not pair["same"]]
        self.assertEqual(len(negatives), LABELS["summary"]["same_false"])
        for pair in negatives:
            with self.subTest(pair=pair["id"], a=pair["a"], b=pair["b"]):
                self.assertFalse(merged(pair))

    def test_v1_expectation_for_every_pair(self):
        for pair in LABELS["pairs"]:
            with self.subTest(pair=pair["id"]):
                self.assertEqual(merged(pair), pair["v1_expected"] == "merge")

    def test_merge_precision_and_recall(self):
        pairs = LABELS["pairs"]
        merges = [pair for pair in pairs if merged(pair)]
        positives = [pair for pair in pairs if pair["same"]]
        covered = [pair for pair in positives if pair["covered_by"] == "alias_table"]
        self.assertEqual(len(merges), LABELS["summary"]["v1_merges_expected"])
        self.assertEqual(sum(pair["same"] for pair in merges) / len(merges), 1.0)
        recall = sum(merged(pair) for pair in positives) / len(positives)
        self.assertEqual(recall, LABELS["summary"]["expected_merge_recall"])
        self.assertTrue(covered and all(merged(pair) for pair in covered))
        misses = sorted(pair["id"] for pair in positives if not merged(pair))
        self.assertEqual(len(misses), LABELS["summary"]["known_under_merges"])

    def test_alias_merges_record_their_entry(self):
        for pair in LABELS["pairs"]:
            if pair["covered_by"] != "alias_table":
                continue
            with self.subTest(pair=pair["id"]):
                result = normalize(pair["a"], pair["dimension"], ALIAS_TABLE)
                self.assertEqual((result.rule, result.alias_entry_id), ("alias_table", pair["alias_entry_id"]))


class AliasTableTests(unittest.TestCase):
    def test_v1_table_is_the_reviewed_table(self):
        self.assertEqual([(item.entry_id, item.dimension, item.canonical, item.aliases) for item in ALIAS_TABLE_V1],
                         [(item["entry_id"], item["dimension"], item["canonical"], tuple(item["aliases"]))
                          for item in LABELS["alias_entries_under_test"]])
        # A change to the table changes config_digest, so it must be deliberate.
        self.assertEqual(ALIAS_TABLE_DIGEST, PINNED_ALIAS_DIGEST)

    def test_every_alias_has_a_rationale_and_a_labeled_pair(self):
        for item in ALIAS_TABLE_V1:
            self.assertTrue(item.rationale.strip())
            for alias in item.aliases:
                with self.subTest(alias=alias):
                    self.assertTrue(any(
                        pair["same"] and pair.get("alias_entry_id") == item.entry_id
                        and canonical_key(pair["a"]) == alias and canonical_key(pair["b"]) == item.canonical
                        for pair in LABELS["pairs"]))

    def test_dataset_guard_cases(self):
        for case in LABELS["guard_cases"]:
            with self.subTest(case=case["id"]):
                if "dimension_scoping" in case:
                    scoped = case["dimension_scoping"]
                    self.assertEqual(normalize(scoped["raw"], scoped["dimension"], ALIAS_TABLE).canonical,
                                     case["expected_canonical"])
                    continue
                entries = [entry(item) for item in case.get("entries", [case.get("entry")])]
                if case["expected"] == "rejected":
                    with self.assertRaises(AliasTableError):
                        load_alias_table(entries)
                else:
                    load_alias_table(entries)

    def test_resnet_50_101_alias_is_rejected_at_load(self):
        with self.assertRaisesRegex(AliasTableError, "numeric guard"):
            load_alias_table([AliasEntry("bad", "method", "resnet 50", ("resnet 101",), "wrong")])
        self.assertFalse(numeric_guard("resnet 101", "resnet 50"))
        self.assertFalse(numeric_guard("map .5", "map 0.5"))
        self.assertFalse(numeric_guard("lr 1e5", "lr 1e-5"))
        self.assertTrue(numeric_guard("rpi 4", "raspberry pi 4"))

    def test_other_unsafe_entries_are_rejected(self):
        cases = {
            "duplicate alias entry": [AliasEntry("x", "metric", "latency", ("lat",)),
                                      AliasEntry("x", "metric", "throughput", ("tput",))],
            "unknown dimension": [AliasEntry("x", "problem", "latency", ("lat",))],
            "not a canonical key": [AliasEntry("x", "condition", "Raspberry Pi 4", ("rpi 4",))],
            "alias 'RPi4' is not": [AliasEntry("x", "condition", "raspberry pi 4", ("RPi4",))],
            "equals its canonical": [AliasEntry("x", "metric", "latency", ("latency",))],
            "at least one alias": [AliasEntry("x", "metric", "latency", ())],
            "alias chain": [AliasEntry("a", "metric", "latency", ("lat",)),
                            AliasEntry("b", "metric", "delay", ("latency",))],
            # Dataset case g05 is also caught by the numeric guard ("rpi board" has no digit),
            # so this case isolates the one-canonical-per-alias rule.
            "already claimed": [AliasEntry("a", "metric", "latency", ("lag",)),
                                AliasEntry("b", "metric", "delay", ("lag",))],
        }
        for message, entries in cases.items():
            with self.subTest(message=message), self.assertRaisesRegex(AliasTableError, message):
                load_alias_table(entries)

    def test_aliases_stay_within_their_dimension(self):
        for dimension in ("method", "dataset", "metric"):
            with self.subTest(dimension=dimension):
                result = normalize("RPi 4", dimension, ALIAS_TABLE)
                self.assertEqual((result.canonical, result.rule, result.alias_entry_id), ("rpi 4", "deterministic", None))
        result = normalize("RPi 4", "condition", ALIAS_TABLE)
        self.assertEqual((result.canonical, result.rule), ("raspberry pi 4", "alias_table"))
        with self.assertRaises(ValueError):
            normalize("RPi 4", "problem", ALIAS_TABLE)

    def test_a_canonical_maps_to_itself_deterministically(self):
        result = normalize("Raspberry Pi 4", "condition", ALIAS_TABLE)
        self.assertEqual((result.canonical, result.rule, result.alias_entry_id), ("raspberry pi 4", "deterministic", None))


def citation(evidence_id: str, quote: str, resolved: bool = True) -> CitedSpan:
    return CitedSpan(evidence_id=evidence_id, kind="analysis_slice", study_id="s1", version_id="v1",
                     document_id="d1", page=1, start=0, end=len(quote), quote=quote, resolved=resolved)


def claim(qualifiers, clauses, citations, *, subject="The benchmark", value="did not report latency",
          tier="verified", claim_id="c1") -> ClaimRecord:
    return ClaimRecord(
        claim_id=claim_id, origin="strategy_C", study_id="s1", version_id="v1", document_id="d1", field="metrics",
        value=value, subject=subject, attribute="metric",
        qualifiers=tuple(Qualifier(name=name, value=text) for name, text in qualifiers),
        polarity="explicit_negative", verdict="fully_supported" if tier == "verified" else "partially_supported",
        clause_support=tuple(ClauseSupport(claim=text, spans=tuple(
            ClauseSpan(passage_id=passage, quote=quote, qualifier=None) for passage, quote in spans))
            for text, spans in clauses),
        citations=tuple(citations), tier=tier, tier_reasons=() if tier == "verified" else ("verdict_partially_supported",))


SOURCE = "The benchmark measured accuracy but did not report latency on a Raspberry Pi 4."


def fixture_claim(**overrides):
    values = dict(
        qualifiers=[("metric", "latency"), ("condition", "Raspberry Pi 4")],
        clauses=[("The benchmark did not report latency on a Raspberry Pi 4.", [("p1", SOURCE)]),
                 ("latency", [("p1", "latency")]),
                 ("Raspberry Pi 4", [("p1", "Raspberry Pi 4")])],
        citations=[citation("p1", SOURCE)])
    values.update(overrides)
    return claim(**values)


class AnchoredLabelTests(unittest.TestCase):
    def test_fixture_claim_gives_two_anchored_labels(self):
        result = anchored_labels(fixture_claim(), ALIAS_TABLE)
        self.assertEqual(result.rejected, ())
        self.assertEqual([(item.dimension, item.raw, item.canonical, item.rule, item.anchor_evidence_id)
                          for item in result.labels],
                         [("metric", "latency", "latency", "deterministic", "p1"),
                          ("condition", "Raspberry Pi 4", "raspberry pi 4", "deterministic", "p1")])
        self.assertTrue(all(item.anchor_claim_id == "c1" for item in result.labels))

    def test_raw_is_byte_preserved(self):
        raw = "Raspberry Pi 4B"
        quote = f"Latency was measured on a {raw}."
        record = fixture_claim(qualifiers=[("condition", raw)], clauses=[(raw, [("p1", raw)])],
                               citations=[citation("p1", quote)])
        [label] = anchored_labels(record, ALIAS_TABLE).labels
        self.assertEqual(label.raw.encode("utf-8"), raw.encode("utf-8"))
        self.assertEqual((label.canonical, label.rule, label.alias_entry_id),
                         ("raspberry pi 4", "alias_table", "condition-raspberry-pi-4"))

    def test_subject_and_free_text_never_become_entities(self):
        record = fixture_claim(qualifiers=[], subject="ResNet-50", value="ResNet-50 on ImageNet-1k")
        self.assertEqual(anchored_labels(record, ALIAS_TABLE).labels, ())
        # Qualifiers outside the four dimensions are ignored, not rejected.
        record = fixture_claim(qualifiers=[("comparator", "latency"), ("unit", "ms")])
        result = anchored_labels(record, ALIAS_TABLE)
        self.assertEqual((result.labels, result.rejected), ((), ()))

    def test_unverified_claim_gives_no_entity(self):
        record = fixture_claim(tier="unverified")
        self.assertEqual(anchored_labels(record, ALIAS_TABLE).labels, ())

    def test_unanchored_label_gives_no_entity(self):
        cases = {
            # The qualifier never appears in the cited text.
            "not_in_cited_span": fixture_claim(
                qualifiers=[("condition", "Jetson Nano")],
                clauses=[("Jetson Nano", [("p1", "Raspberry Pi 4")])]),
            # No clause for the qualifier.
            "no_qualifier_clause": fixture_claim(qualifiers=[("dataset", "COCO")]),
            # The span names a passage the claim does not cite.
            "not_in_cited_span ": fixture_claim(
                qualifiers=[("metric", "latency")], clauses=[("latency", [("p9", "latency")])]),
            # The span quote is not inside the cited passage.
            "not_in_cited_span  ": fixture_claim(
                qualifiers=[("metric", "throughput")], clauses=[("throughput", [("p1", "throughput")])]),
            # The label has no tokens.
            "empty_canonical": fixture_claim(qualifiers=[("metric", "—")], clauses=[("—", [("p1", "latency")])]),
        }
        for reason, record in cases.items():
            with self.subTest(reason=reason.strip()):
                result = anchored_labels(record, ALIAS_TABLE)
                self.assertEqual(result.labels, ())
                self.assertEqual(len(result.rejected), 1)
                self.assertTrue(result.rejected[0].startswith("label_unanchored:c1:"))
                self.assertTrue(result.rejected[0].endswith(":" + reason.strip()))

    def test_unresolved_citation_cannot_anchor(self):
        record = fixture_claim(citations=[citation("p1", SOURCE), citation("p2", "latency", resolved=False)],
                               tier="audit_only", qualifiers=[("metric", "latency")],
                               clauses=[("latency", [("p2", "latency")])])
        self.assertEqual(anchored_labels(record, ALIAS_TABLE).labels, ())

    def test_label_inside_a_longer_name_or_number_is_not_anchored(self):
        cases = [
            ("mAP@0.5", "We report mAP@0.5:0.95 on COCO."),
            ("Raspberry Pi 4", "Measured on a Raspberry Pi 400."),
            ("Raspberry Pi 4", "Measured on a Raspberry Pi 4B."),
            ("20 °C", "Tested at -20 °C."),
            ("20 °C", "Tested at −20 °C."),
            ("BERT", "We fine-tune BERT-base."),
            ("base", "We fine-tune BERT-base."),
            ("50", "We use ResNet-50."),
            ("5", "A learning rate of 0.5 was used."),
            ("accuracy 5", "accuracy 5% lower"),
            ("1", "batch size 1,000"),
            ("ResNet", "ResNets were used."),
            # Known recall miss: a hyphenated suffix cannot be told apart from a variant name
            # ("BERT-base"), so "ResNet-50-based" does not anchor "ResNet-50".
            ("ResNet-50", "ResNet-50-based backbones"),
        ]
        for label, quote in cases:
            with self.subTest(label=label, quote=quote):
                self.assertFalse(bounded_occurrence(label, quote))

    def test_whole_phrase_occurrences_are_anchored(self):
        cases = [
            ("mAP@0.5", "We report mAP@0.5 on COCO."),
            ("Raspberry Pi 4", "on a Raspberry Pi 4, the model"),
            ("Raspberry Pi 4", "(Raspberry Pi 4)"),
            ("-20 °C", "Tested at -20 °C."),
            ("BERT-base", "We fine-tune BERT-base."),
            ("latency", "latency"),
            ("ResNet-50", "ResNet-50 based backbones"),
            ("latency", "latency."),
        ]
        for label, quote in cases:
            with self.subTest(label=label, quote=quote):
                self.assertTrue(bounded_occurrence(label, quote))

    def test_truncated_label_inside_cited_text_is_rejected_end_to_end(self):
        quote = "We report mAP@0.5:0.95 on COCO."
        record = fixture_claim(qualifiers=[("metric", "mAP@0.5")], clauses=[("mAP@0.5", [("p1", quote)])],
                               citations=[citation("p1", quote)])
        result = anchored_labels(record, ALIAS_TABLE)
        self.assertEqual(result.labels, ())
        self.assertEqual(result.rejected, ("label_unanchored:c1:metric:not_in_cited_span",))


class FrozenScenarioLabelTests(unittest.TestCase):
    """Anchored labels of every scenario claim: the 14 Engine 2-shaped scenarios through the real
    seed and adapter, the other 9 gated directly. The graph and conflict rules come later
    (RC-T04, RC-T05); here every expected entity edge and conflict context must be derivable."""

    @classmethod
    def setUpClass(cls):
        cls.claims, cls.specs = {}, {}
        for scenario_id, (spec, loaded) in seeded_inputs().items():
            cls.specs[scenario_id] = spec
            cls.claims[scenario_id] = {item.claim_id: item for study in loaded.studies for item in study.claims}
        for spec in load_dataset("engine3-scenarios-v1")["scenarios"]:
            if spec["id"] not in cls.specs:
                cls.specs[spec["id"]] = spec
                cls.claims[spec["id"]] = direct_strategy_claims(spec)
        cls.labels = {scenario_id: {claim_id: anchored_labels(item, ALIAS_TABLE) for claim_id, item in claims.items()}
                      for scenario_id, claims in cls.claims.items()}

    def keys(self, scenario_id, claim_id):
        return {f"{item.dimension}:{item.canonical}" for item in self.labels[scenario_id][claim_id].labels}

    def test_every_scenario_is_covered(self):
        self.assertEqual(len(self.claims), 23)

    def test_every_expected_entity_edge_has_an_anchored_label(self):
        for scenario_id, spec in self.specs.items():
            for relation, source, target, claim_id, *_ in spec["expected"].get("edges") or []:
                if target.startswith("claim:"):
                    continue
                with self.subTest(scenario=scenario_id, claim=claim_id, target=target):
                    self.assertIn(target, self.keys(scenario_id, claim_id))

    def test_expected_conflict_context_is_the_label_intersection(self):
        checked = 0
        for scenario_id, spec in self.specs.items():
            for conflict in spec["expected"].get("conflicts") or []:
                with self.subTest(scenario=scenario_id, conflict=conflict["claim_a"]):
                    context = self.keys(scenario_id, conflict["claim_a"]) & self.keys(scenario_id, conflict["claim_b"])
                    self.assertEqual(sorted(context), conflict["normalized_context"])
                    checked += 1
        self.assertEqual(checked, 3)

    def test_only_sc22_has_an_unanchored_label(self):
        rejected = {scenario_id: [reason for result in labels.values() for reason in result.rejected]
                    for scenario_id, labels in self.labels.items()}
        self.assertEqual({key: value for key, value in rejected.items() if value},
                         {"sc22-unanchored-label": ["label_unanchored:sc22-methods:method:not_in_cited_span"]})

    def test_rc02_alias_and_distinct_models(self):
        scenario_id = "sc21-alias-and-distinct-models"
        [pi4b] = [item for item in self.labels[scenario_id]["sc21-pi4b-metrics"].labels if item.dimension == "condition"]
        self.assertEqual((pi4b.raw, pi4b.canonical, pi4b.rule, pi4b.alias_entry_id),
                         ("Raspberry Pi 4B", "raspberry pi 4", "alias_table", "condition-raspberry-pi-4"))
        self.assertEqual(self.keys(scenario_id, "sc21-pi4b-methods"), {"method:resnet 50"})
        self.assertEqual(self.keys(scenario_id, "sc21-pi4-methods"), {"method:resnet 101"})

    def test_subject_only_method_is_a_recorded_recall_miss(self):
        scenario_id = "sc23-scoped-negative-and-subject-only-method"
        [miss] = self.specs[scenario_id]["expected"]["known_recall_misses"]
        self.assertNotIn(miss["expected_label"], self.keys(scenario_id, miss["claim"]))
        self.assertEqual(self.labels[scenario_id][miss["claim"]].rejected, ())

    def test_labels_only_from_verified_claims(self):
        for scenario_id, claims in self.claims.items():
            for claim_id, item in claims.items():
                if item.tier != "verified":
                    with self.subTest(scenario=scenario_id, claim=claim_id):
                        self.assertEqual(self.labels[scenario_id][claim_id].labels, ())


class FakeNormalizer:
    """Test-only proposer (final plan §7.2)."""

    identity = "fake-proposer"

    def __init__(self, proposals):
        self.proposals = tuple(proposals)
        self.calls = 0

    def propose(self, dimension, canonical_keys):
        self.calls += 1
        return self.proposals


class ProposalTests(unittest.TestCase):
    KEYS = ("resnet 50", "resnet 101", "resnet 50 backbone", "raspberry pi 4", "rpi 4", "latency", "delay", "lag")

    def test_disabled_normalizer_makes_zero_calls(self):
        normalizer = DisabledNormalizer()
        with mock.patch.object(DisabledNormalizer, "propose", wraps=normalizer.propose) as propose:
            review = review_proposals(normalizer, "method", self.KEYS, ALIAS_TABLE)
        propose.assert_not_called()
        self.assertEqual((review.accepted, review.rejected, normalizer.calls, normalizer.identity),
                         ((), (), 0, "disabled"))

    def test_proposals_breaking_the_guard_are_dropped_with_a_reason(self):
        bad = {
            "numeric_guard": AliasProposal("method", "resnet 50", "resnet 101", "looks similar"),
            "wrong_dimension": AliasProposal("metric", "resnet 50", "resnet 50 backbone", "same model"),
            "unknown_label": AliasProposal("method", "resnet 50", "resnet 50 v 1.5", "same model"),
            "not_canonical_form": AliasProposal("method", "resnet 50", "ResNet-50 backbone", "same model"),
            "empty_or_identical": AliasProposal("method", "resnet 50", "resnet 50", "same"),
            "missing_rationale": AliasProposal("method", "resnet 50", "resnet 50 backbone", " "),
        }
        normalizer = FakeNormalizer(bad.values())
        review = review_proposals(normalizer, "method", self.KEYS, ALIAS_TABLE)
        self.assertEqual(normalizer.calls, 1)
        self.assertEqual(review.accepted, ())
        self.assertEqual([reason for _, reason in review.rejected], list(bad))

    def test_proposals_cannot_remap_or_chain_existing_aliases(self):
        normalizer = FakeNormalizer([
            AliasProposal("condition", "raspberry pi 4", "rpi 4", "already an alias"),
            AliasProposal("condition", "rpi 4", "raspberry pi 4", "reverse of the table"),
        ])
        review = review_proposals(normalizer, "condition", self.KEYS, ALIAS_TABLE)
        self.assertEqual([reason for _, reason in review.rejected], ["alias_already_mapped", "alias_is_canonical"])

    def test_proposals_are_checked_against_each_other(self):
        normalizer = FakeNormalizer([
            AliasProposal("metric", "latency", "delay", "synonym"),
            AliasProposal("metric", "lag", "delay", "claims delay again"),
            AliasProposal("metric", "delay", "lag", "chain through an accepted alias"),
            AliasProposal("metric", "lag", "latency", "accepted canonical used as alias"),
        ])
        review = review_proposals(normalizer, "metric", self.KEYS, ALIAS_TABLE)
        self.assertEqual(review.accepted, (normalizer.proposals[0],))
        self.assertEqual([reason for _, reason in review.rejected],
                         ["alias_already_mapped", "canonical_is_alias", "alias_is_canonical"])


if __name__ == "__main__":
    unittest.main()

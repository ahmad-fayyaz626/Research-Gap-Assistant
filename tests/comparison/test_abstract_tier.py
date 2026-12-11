"""Decision G (decision-first DF-05): abstract screening statements form a labelled tier that never
becomes a fact. Planted violations of the abstract-tier contracts and INV-11 are caught."""

import unittest

from pydantic import ValidationError

from research_gap.comparison.aliases import ALIAS_TABLE
from research_gap.comparison.contracts import ABSTRACT_STATUS, CellClaim, GraphEdge
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.gaps import aggregate_gap_support, gap_check
from research_gap.comparison.invariants import ComparisonInvariantError, validate, violations

from .seed import seeded_inputs
from .test_invariants import replace_cell


class AbstractTierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = seeded_inputs()["sc24-abstract-tier"][1]
        cls.snapshot = ComparisonEngine().assemble(cls.data)
        cls.cell = next(row for row in cls.snapshot.matrix.rows).cells["findings"]
        cls.edge = next(item for item in cls.snapshot.edges if item.tier == "abstract")

    def assertViolation(self, snapshot, prefix):
        found = violations(snapshot, self.data, ALIAS_TABLE)
        self.assertTrue(any(item.startswith(prefix) for item in found), found)
        with self.assertRaises(ComparisonInvariantError):
            validate(snapshot, self.data, ALIAS_TABLE)

    def test_abstract_statement_is_shown_but_never_counted(self):
        self.assertEqual(self.cell.status, ABSTRACT_STATUS)
        self.assertEqual((self.cell.claims, self.cell.normalized_labels), ((), ()))
        self.assertEqual(self.cell.evidence_ids, (self.cell.observations[0].span.evidence_id,))
        self.assertEqual(self.edge.target_id, "claim:abstract:edgevit:findings")
        self.assertEqual([(item.dimension, item.key) for item in self.snapshot.support_counts],
                         [("method", "knowledge distillation")])
        self.assertFalse(any(item.anchor_claim_id.startswith("abstract:") for item in self.snapshot.labels))
        self.assertEqual(self.snapshot.conflicts, ())
        # The verified methods claim outranks the abstract statement of the same field.
        methods = next(row for row in self.snapshot.matrix.rows).cells["methods"]
        self.assertEqual(methods.status, "supported")
        self.assertFalse(any(item.claim_id == "abstract:edgevit:methods" for item in self.snapshot.edges))

    def test_abstract_evidence_never_establishes_a_gap(self):
        scored = self.cell.version_id
        check = gap_check(self.snapshot, "edgevit", scored, ("findings",), "hypothesis")
        self.assertEqual(check.strength, "tentative")
        twice = [check, check.model_copy(update={"study_id": "another-study"})]
        self.assertEqual(aggregate_gap_support(twice), "tentative")

    def test_contracts_reject_an_abstract_cell_or_edge_that_carries_a_fact(self):
        claim = CellClaim(claim_id="c", version_id=self.cell.version_id, polarity="supported", value="v",
                          evidence_ids=("e",), primary=True)
        for update in ({"claims": (claim,)}, {"evidence_ids": ("other",)}, {"original_values": ("changed",)},
                       {"evidence_level": "verified"}, {"reason": "x"}, {"observations": ()}):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                type(self.cell).model_validate({**self.cell.model_dump(), **update})
        for update in ({"polarity": "explicit_negative"}, {"target_id": "method:knowledge distillation"},
                       {"tier": "verified"}, {"claim_id": "sc24-methods"}):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                GraphEdge.model_validate({**self.edge.model_dump(), **update})

    def test_inv11_catches_hidden_missing_or_invented_abstract_evidence(self):
        hidden = replace_cell(self.snapshot, "edgevit", "findings", status="insufficient_evidence",
                              version_id=None, original_values=(), evidence_ids=(), evidence_level=None,
                              observations=(), reason="hidden")
        self.assertViolation(hidden, "INV-11:abstract_statement_not_shown")
        dropped = self.snapshot.model_copy(update={"edges": tuple(item for item in self.snapshot.edges
                                                                  if item.tier != "abstract")})
        self.assertViolation(dropped, "INV-11:abstract_edge_count")
        invented = self.edge.model_copy(update={"claim_id": "abstract:edgevit:methods",
                                                "target_id": "claim:abstract:edgevit:methods",
                                                "edge_id": "invented"})
        snapshot = self.snapshot.model_copy(update={"edges": tuple(sorted((*self.snapshot.edges, invented),
                                                                          key=lambda item: item.edge_id))})
        self.assertViolation(snapshot, "INV-11:abstract_edge_without_statement")


if __name__ == "__main__":
    unittest.main()


class LiveDataRegressionTests(unittest.TestCase):
    """Defects found in the 2026-12-11 decision-first live run."""

    def test_ambiguous_matches_recorded_as_version_ids_reach_their_studies(self):
        from types import SimpleNamespace

        from research_gap.comparison.engine2_adapter import ambiguous_partners

        def study(sid, *versions):
            return SimpleNamespace(id=sid, versions=tuple(SimpleNamespace(version_id=v) for v in versions))

        discovery = SimpleNamespace(
            selected=(study("s1", "arxiv:2206.07269v2", "openalex:W1"), study("s2", "core:391334378"),
                      study("s3", "core:1")),
            # Engine 1 writes version pairs; seeded fixtures write study pairs; one partner is not shortlisted;
            # one pair lies inside a single study.
            ambiguous_matches=(("arxiv:2206.07269v2", "core:391334378"), ("s3", "s1"),
                               ("core:1", "core:not-shortlisted"), ("openalex:W1", "arxiv:2206.07269v2")))
        self.assertEqual(ambiguous_partners(discovery), {"s1": ("s2", "s3"), "s2": ("s1",), "s3": ("s1",)})

    def test_a_study_outside_the_screened_subset_says_so(self):
        from research_gap.comparison.contracts import VersionInput
        from research_gap.comparison.matrix import version_state

        base = dict(version_id="v", roles=("acquired", "scored"), kind="published", availability="abstract_only", document_id="d",
                    parsing="not_attempted")
        self.assertEqual(version_state(VersionInput(**base, screening_status="not_selected"), "methods").reason,
                         "not_selected_for_screening")
        self.assertEqual(version_state(VersionInput(**base), "methods").reason, "screening_not_run")

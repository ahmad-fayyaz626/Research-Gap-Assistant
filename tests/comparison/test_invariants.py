"""RC-T06: each pre-commit invariant (final plan §9.1) catches a planted violation and stays silent on
every valid frozen input."""

import unittest

from research_gap.comparison.aliases import ALIAS_TABLE
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.invariants import ComparisonInvariantError, validate, violations

from .direct import direct_input, edge_latency_input
from .seed import load_dataset, seeded_inputs


def replace_cell(snapshot, study, field, **update):
    rows = tuple(row.model_copy(update={"cells": {**row.cells, field: row.cells[field].model_copy(update=update)}})
                 if row.study_id == study else row for row in snapshot.matrix.rows)
    return snapshot.model_copy(update={"matrix": snapshot.matrix.model_copy(update={"rows": rows})})


class InvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = edge_latency_input("expanded-v2")
        cls.snapshot = ComparisonEngine().assemble(cls.data)
        cls.unverified = "claim-not-in-the-input"

    def assertViolation(self, snapshot, prefix):
        found = violations(snapshot, self.data, ALIAS_TABLE)
        self.assertTrue(any(item.startswith(prefix) for item in found), found)
        with self.assertRaises(ComparisonInvariantError):
            validate(snapshot, self.data, ALIAS_TABLE)

    def edge_update(self, **update):
        edges = (self.snapshot.edges[0].model_copy(update=update), *self.snapshot.edges[1:])
        return self.snapshot.model_copy(update={"edges": edges})

    def test_valid_inputs_have_no_violations(self):
        inputs = [edge_latency_input(corpus) for corpus in ("starting-v1", "expanded-v2")]
        seeded = seeded_inputs()
        for spec in load_dataset("engine3-scenarios-v2")["scenarios"]:
            inputs += [seeded[spec["id"]][1] if loader == "engine2_seed" else direct_input(spec)
                       for loader in spec["loaders"]]
        engine = ComparisonEngine()
        for data in inputs:
            with self.subTest(corpus=data.corpus_id):
                self.assertEqual(violations(engine.assemble(data), data, ALIAS_TABLE), [])
        self.assertEqual(len(inputs), 32)

    def test_inv01_edge_from_an_unverified_claim_or_with_other_evidence(self):
        self.assertViolation(self.edge_update(claim_id=self.unverified), "INV-01:edge_claim_not_verified")
        self.assertViolation(self.edge_update(evidence_ids=("not-a-citation",)), "INV-01:edge_evidence_mismatch")

    def test_inv02_edge_outside_the_corpus(self):
        self.assertViolation(self.edge_update(corpus_id="another-corpus"), "INV-02:edge_corpus")
        self.assertViolation(self.edge_update(version_id="other-version"), "INV-02:evidence_outside_corpus_or_version")

    def test_inv03_conflict_side_from_a_duplicate_claim(self):
        duplicate = next(item for row in self.snapshot.matrix.rows for cell in row.cells.values()
                         for item in cell.claims if item.duplicate_of)
        pair = self.snapshot.conflicts[0]
        side = "claim_a" if pair.study_a == "benchmark" else "claim_b"
        planted = self.snapshot.model_copy(update={"conflicts": (pair.model_copy(update={side: duplicate.claim_id}),)})
        self.assertViolation(planted, "INV-03:ineligible_conflict_side")

    def test_inv04_missing_row_or_field(self):
        rows = self.snapshot.matrix.rows[1:]
        self.assertViolation(self.snapshot.model_copy(
            update={"matrix": self.snapshot.matrix.model_copy(update={"rows": rows})}), "INV-04:rows")
        row = self.snapshot.matrix.rows[0]
        cells = {key: value for key, value in row.cells.items() if key != "limitations"}
        rows = (row.model_copy(update={"cells": cells}), *self.snapshot.matrix.rows[1:])
        self.assertViolation(self.snapshot.model_copy(
            update={"matrix": self.snapshot.matrix.model_copy(update={"rows": rows})}), "INV-04:missing_fields")

    def test_inv05_counts_are_recomputed(self):
        self.assertViolation(self.snapshot.model_copy(update={"support_counts": self.snapshot.support_counts[1:]}),
                             "INV-05")
        count = self.snapshot.support_counts[0]
        inflated = count.model_copy(update={"supported_studies": tuple(sorted({*count.supported_studies, "zz"}))})
        self.assertViolation(self.snapshot.model_copy(
            update={"support_counts": (inflated, *self.snapshot.support_counts[1:])}), "INV-05")

    def test_inv06_original_value_must_be_byte_equal(self):
        row, field = next((row, field) for row in self.snapshot.matrix.rows for field, cell in row.cells.items()
                          if cell.claims)
        values = (row.cells[field].original_values[0] + " ",) + row.cells[field].original_values[1:]
        self.assertViolation(replace_cell(self.snapshot, row.study_id, field, original_values=values),
                             "INV-06:original_values")
        label = self.snapshot.labels[0]
        self.assertViolation(self.snapshot.model_copy(
            update={"labels": (label.model_copy(update={"raw": label.raw.upper() + "x"}), *self.snapshot.labels[1:])}),
            "INV-06:raw_label")

    def test_inv07_numeric_guard_and_anchoring(self):
        label = self.snapshot.labels[0]
        self.assertViolation(self.snapshot.model_copy(
            update={"labels": (label.model_copy(update={"canonical": label.canonical + " 5"}),
                               *self.snapshot.labels[1:])}), "INV-07:numeric_guard")
        self.assertViolation(self.snapshot.model_copy(
            update={"labels": (label.model_copy(update={"anchor_claim_id": self.unverified}),
                               *self.snapshot.labels[1:])}), "INV-07:label_not_anchored")

    def test_inv08_conflicts_never_assert_contradiction(self):
        pair = self.snapshot.conflicts[0]
        for update in ({"contradiction_asserted": True}, {"study_b": pair.study_a}):
            with self.subTest(update=update):
                self.assertViolation(self.snapshot.model_copy(update={"conflicts": (pair.model_copy(update=update),)}),
                                     "INV-08")

    def test_inv09_unknown_cells_carry_no_evidence(self):
        row, field = next((row, field) for row in self.snapshot.matrix.rows for field, cell in row.cells.items()
                          if cell.status == "unreported")
        self.assertViolation(replace_cell(self.snapshot, row.study_id, field, evidence_ids=("ev",)), "INV-09")

    def test_inv10_no_model_calls_with_the_disabled_normalizer(self):
        usage = self.snapshot.usage.model_copy(update={"model_calls": 1})
        self.assertViolation(self.snapshot.model_copy(update={"usage": usage}), "INV-10")


if __name__ == "__main__":
    unittest.main()

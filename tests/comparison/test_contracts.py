"""Engine 3 contract invariants: evidence, unknown states, conflicts and snapshot identity."""

from unittest import TestCase

from pydantic import ValidationError

from research_gap.comparison.contracts import (CellClaim, ConflictPair, ComparisonMatrix, ComparisonUsage,
                                               GapCheck, GraphEdge, HandoffDiscrepancy, MatrixCell, MatrixRow,
                                               NormalizedLabel,
                                               ScreeningObservation, StudyInput, VersionInput)
from research_gap.understanding.contracts import FIELDS, FieldEvidence
from research_gap.understanding.field_profiles import PaperHandoff

from .builders import QUOTE, cell_claim, claim, edge, factual_cell, row, snapshot, span, unknown_cell


def conflict(**overrides):
    values = dict(conflict_id="conflict", kind="coverage_contrast", dimension="metric",
                  normalized_context=("condition:raspberry pi 4", "metric:latency"),
                  study_a="benchmark", study_b="counterexample", version_a="benchmark-v2",
                  version_b="followup-v1", claim_a="claim-n", claim_b="claim-p", evidence_a=("ev-n",),
                  evidence_b=("ev-p",), reason="fixture", requires_review=False, context_complete=True)
    return ConflictPair(**(values | overrides))


class GraphEdgeTests(TestCase):
    def test_factual_edge_requires_evidence(self):
        with self.assertRaises(ValidationError):
            edge(evidence=())

    def test_edge_evidence_is_sorted_unique_and_starts_at_its_study(self):
        self.assertEqual(edge(evidence=("a", "b")).evidence_ids, ("a", "b"))
        for evidence in (("b", "a"), ("a", "a")):
            with self.subTest(evidence=evidence), self.assertRaises(ValidationError):
                edge(evidence=evidence)
        with self.assertRaisesRegex(ValidationError, "starts at its study"):
            GraphEdge(**(edge().model_dump() | {"source_id": "study:other"}))

    def test_polarity_is_supported_or_explicit_negative_only(self):
        for polarity in ("unreported", "insufficient_evidence", "unavailable", "negative"):
            with self.subTest(polarity=polarity), self.assertRaises(ValidationError):
                GraphEdge(**(edge().model_dump() | {"polarity": polarity}))


class ClaimGateContractTests(TestCase):
    def test_verified_claim_accepts_complete_evidence(self):
        record = claim()
        self.assertEqual(record.tier, "verified")
        self.assertEqual(record.evidence_ids, ("ev-a",))

    def test_verified_claim_rejects_each_missing_requirement(self):
        cases = {
            "legacy supported verdict": dict(verdict="supported"),
            "partial verdict": dict(verdict="partially_supported"),
            "no clause evidence": dict(clause=False),
            "unresolved citation": dict(citations=(span(resolved=False),)),
            "no citations": dict(citations=()),
            "possible conflicts": dict(possible_conflicts=("claim-b",)),
            "missing polarity": dict(polarity=None),
            "citation from another version": dict(citations=(span(version="study-a-v2"),)),
            "abstract span": dict(citations=(span(kind="abstract_span"),)),
            "rejection reasons": dict(tier_reasons=("fixture",)),
        }
        for name, overrides in cases.items():
            with self.subTest(name), self.assertRaises(ValidationError):
                claim(**overrides)

    def test_on_demand_verified_claim_has_no_polarity(self):
        self.assertIsNone(claim(origin="on_demand", polarity=None).polarity)
        with self.assertRaisesRegex(ValidationError, "no polarity"):
            claim(origin="on_demand", polarity="supported")

    def test_non_verified_claims_are_kept_with_reasons(self):
        record = claim(verdict="supported", tier="unverified", tier_reasons=("legacy_supported_verdict",))
        self.assertEqual(record.tier_reasons, ("legacy_supported_verdict",))
        audit = claim(citations=(span(resolved=False, end=5),), tier="audit_only",
                      tier_reasons=("citation_unresolved",))
        self.assertFalse(audit.citations[0].resolved)
        with self.assertRaisesRegex(ValidationError, "record why"):
            claim(verdict="partially_supported", tier="unverified")

    def test_resolved_citation_must_cover_its_quote_exactly(self):
        with self.assertRaisesRegex(ValidationError, "exactly its quoted characters"):
            span(end=10 + len(QUOTE) + 1)
        self.assertEqual(span(end=11, resolved=False).end, 11)

    def test_citation_without_a_stored_record_is_never_resolved(self):
        self.assertFalse(span(kind="missing_record", resolved=False).resolved)
        with self.assertRaisesRegex(ValidationError, "without a stored record"):
            span(kind="missing_record")
        with self.assertRaises(ValidationError):
            claim(citations=(span(kind="missing_record", resolved=False),))

    def test_screening_observation_is_abstract_only(self):
        abstract = span(kind="abstract_span")
        observation = ScreeningObservation(study_id="study-a", version_id="study-a-v1", field="metrics",
                                           value="latency", span=abstract)
        self.assertEqual(observation.span.kind, "abstract_span")
        with self.assertRaisesRegex(ValidationError, "abstract span"):
            ScreeningObservation(study_id="study-a", version_id="study-a-v1", field="metrics",
                                 value="latency", span=span())


class MatrixCellTests(TestCase):
    def test_factual_cell_requires_a_primary_verified_claim_and_its_evidence(self):
        self.assertEqual(factual_cell().status, "supported")
        with self.assertRaisesRegex(ValidationError, "primary verified claim"):
            MatrixCell(study_id="study-a", field="metrics", status="supported", version_id="study-a-v1",
                       original_values=(QUOTE,), evidence_ids=("ev",))
        with self.assertRaisesRegex(ValidationError, "equal its claims' evidence"):
            MatrixCell(study_id="study-a", field="metrics", status="supported", version_id="study-a-v1",
                       original_values=(QUOTE,), evidence_ids=("other",), claims=(cell_claim(),))
        with self.assertRaisesRegex(ValidationError, "status and version"):
            MatrixCell(study_id="study-a", field="metrics", status="explicit_negative", version_id="study-a-v1",
                       original_values=(QUOTE,), evidence_ids=("ev-a",), claims=(cell_claim(),))

    def test_duplicate_claims_keep_their_own_version_and_evidence(self):
        primary = cell_claim("claim-v2", version="study-a-v2", evidence=("ev-v2",))
        duplicate = cell_claim("claim-v1", version="study-a-v1", evidence=("ev-v1",), primary=False,
                               duplicate_of="claim-v2")
        cell = factual_cell(version="study-a-v2", claims=(primary, duplicate))
        self.assertEqual(cell.evidence_ids, ("ev-v1", "ev-v2"))
        with self.assertRaisesRegex(ValidationError, "same cell"):
            factual_cell(version="study-a-v2", claims=(primary, duplicate.model_copy(
                update={"duplicate_of": "elsewhere"})))
        with self.assertRaises(ValidationError):
            CellClaim(claim_id="c", version_id="v", polarity="supported", value="x", evidence_ids=("e",),
                      primary=True, duplicate_of="d")

    def test_unknown_cells_reject_claims_evidence_values_and_labels(self):
        label = NormalizedLabel(label_id="l", raw="latency", canonical="latency", dimension="metric",
                                rule="deterministic", anchor_claim_id="c", anchor_evidence_id="e")
        payloads = {"claims": (cell_claim(),), "evidence_ids": ("ev-a",), "original_values": (QUOTE,),
                    "normalized_labels": (label,), "challenged": True, "cross_version_tension": True}
        for status in ("unreported", "insufficient_evidence", "unavailable"):
            base = unknown_cell(status=status).model_dump()
            for name, value in payloads.items():
                with self.subTest(status=status, field=name), self.assertRaisesRegex(ValidationError, "unknown cell"):
                    MatrixCell.model_validate(base | {name: value})

    def test_unknown_cells_explain_themselves(self):
        with self.assertRaisesRegex(ValidationError, "material examined"):
            MatrixCell(study_id="s", field="metrics", status="unreported")
        for status in ("insufficient_evidence", "unavailable"):
            with self.subTest(status=status), self.assertRaisesRegex(ValidationError, "reason"):
                MatrixCell(study_id="s", field="metrics", status=status)

    def test_challenged_negative_is_never_primary(self):
        # R2 (sc09): the verified on-demand result leads; the negative stays as a non-primary claim.
        primary = cell_claim("od", evidence=("ev-od",))
        negative = cell_claim("neg", polarity="explicit_negative", evidence=("ev-neg",), primary=False)
        challenged = negative.model_copy(update={"challenged": True})
        cell = factual_cell(claims=(primary, challenged))
        self.assertTrue(MatrixCell.model_validate(cell.model_dump() | {"challenged": True}).challenged)
        with self.assertRaisesRegex(ValidationError, "challenged"):
            MatrixCell.model_validate(cell.model_dump() | {"challenged": False})
        lone_negative = factual_cell(polarity="explicit_negative")
        unflagged = factual_cell(claims=(primary, negative))
        for name, base in (("negative primary", lone_negative), ("no negative", factual_cell()),
                           ("no challenged claim", unflagged)):
            with self.subTest(name), self.assertRaisesRegex(ValidationError, "challenged"):
                MatrixCell.model_validate(base.model_dump() | {"challenged": True})
        for bad in ({"primary": True}, {"polarity": "supported"}):
            data = negative.model_dump() | bad | {"challenged": True}
            with self.subTest(bad=bad), self.assertRaisesRegex(ValidationError, "challenged"):
                CellClaim.model_validate(data)


class MatrixRowTests(TestCase):
    def test_row_requires_all_six_fields(self):
        self.assertEqual(set(row().cells), set(FIELDS))
        cells = dict(row().cells)
        del cells["limitations"]
        with self.assertRaisesRegex(ValidationError, "all six"):
            MatrixRow(study_id="study-a", display_version_id="study-a-v1", versions=row().versions, cells=cells)

    def test_cells_cite_only_row_versions(self):
        with self.assertRaisesRegex(ValidationError, "outside its row"):
            row(cells={"metrics": factual_cell(version="study-a-v9")})

    def test_matrix_has_one_sorted_row_per_study(self):
        self.assertEqual(len(ComparisonMatrix(rows=(row("a"), row("b"))).rows), 2)
        for rows in ((row("a"), row("a")), (row("b"), row("a"))):
            with self.subTest(rows=[item.study_id for item in rows]), self.assertRaises(ValidationError):
                ComparisonMatrix(rows=rows)


class ConflictPairTests(TestCase):
    def test_valid_coverage_contrast(self):
        pair = conflict()
        self.assertFalse(pair.contradiction_asserted)

    def test_conflict_within_one_study_is_rejected(self):
        with self.assertRaisesRegex(ValidationError, "two different studies"):
            conflict(study_b="benchmark")

    def test_contradiction_is_never_asserted(self):
        with self.assertRaises(ValidationError):
            conflict(contradiction_asserted=True)

    def test_opposing_findings_require_review_and_both_sides_need_evidence(self):
        with self.assertRaisesRegex(ValidationError, "require review"):
            conflict(kind="finding_polarity_opposition")
        self.assertTrue(conflict(kind="finding_polarity_opposition", requires_review=True).requires_review)
        for side in ("evidence_a", "evidence_b"):
            with self.subTest(side=side), self.assertRaises(ValidationError):
                conflict(**{side: ()})


class LabelAndGapTests(TestCase):
    def test_raw_label_is_preserved_byte_for_byte(self):
        label = NormalizedLabel(label_id="l", raw=" ResNet-50 ", canonical="resnet 50", dimension="method",
                                rule="deterministic", anchor_claim_id="c", anchor_evidence_id="e")
        self.assertEqual(label.raw, " ResNet-50 ")

    def test_alias_entry_is_recorded_exactly_for_alias_table_rule(self):
        base = dict(label_id="l", raw="Raspberry Pi 4B", canonical="raspberry pi 4", dimension="condition",
                    anchor_claim_id="c", anchor_evidence_id="e")
        self.assertEqual(NormalizedLabel(**base, rule="alias_table", alias_entry_id="pi4").alias_entry_id, "pi4")
        for rule, entry in (("alias_table", None), ("deterministic", "pi4")):
            with self.subTest(rule=rule), self.assertRaises(ValidationError):
                NormalizedLabel(**base, rule=rule, alias_entry_id=entry)

    def test_gap_check_routing(self):
        self.assertEqual(GapCheck(study_id="s", version_id="v2", fields=("metrics",), kind="hypothesis",
                                  strength="not_handoff_validated",
                                  reason="acquired_version_has_no_paper_handoff").validator, None)
        with self.assertRaises(ValidationError):
            GapCheck(study_id="s", version_id="v", fields=("metrics",), kind="hypothesis",
                     strength="not_handoff_validated", validator="paper_handoff", reason="x")
        with self.assertRaises(ValidationError):
            GapCheck(study_id="s", version_id="v", fields=("metrics",), kind="hypothesis",
                     strength="verified_basis")
        with self.assertRaisesRegex(ValidationError, "reason"):
            GapCheck(study_id="s", version_id="v", fields=("metrics",), kind="universal_absence",
                     strength="rejected", validator="paper_handoff")
        # R15: Engine 3 rejects on a non-scored version without a validator.
        self.assertIsNone(GapCheck(study_id="s", version_id="v2", fields=("metrics",), kind="universal_absence",
                                   strength="rejected",
                                   reason="paper fields cannot establish universal absence").validator)
        for strength in ("verified_basis", "tentative"):
            with self.subTest(strength=strength), self.assertRaisesRegex(ValidationError, "paper handoff validator"):
                GapCheck(study_id="s", version_id="v2", fields=("metrics",), kind="hypothesis", strength=strength)

    def test_only_scored_version_carries_handoff(self):
        handoff = PaperHandoff(study_id="s", version_id="v1", acquired_version_id="v2", version_mismatch=True,
                               next_stage="none", screening_status="screened",
                               full_text_availability="different_version", index_status="not_run",
                               verified_claim_count=0, evidence_level="abstract",
                               fields={"metrics": FieldEvidence(status="stated", evidence_level="abstract")})
        scored = VersionInput(version_id="v1", roles=("scored",), kind="preprint", handoff=handoff)
        self.assertIs(scored.handoff, handoff)
        with self.assertRaisesRegex(ValidationError, "only the scored version"):
            VersionInput(version_id="v1", roles=("acquired",), kind="preprint", document_id="d", handoff=handoff)
        with self.assertRaisesRegex(ValidationError, "different version"):
            VersionInput(version_id="v2", roles=("scored",), kind="preprint", handoff=handoff)


class VersionInputTests(TestCase):
    def test_profile_and_screening_states_stay_with_their_roles(self):
        state = {"metrics": FieldEvidence(status="stated", evidence_level="abstract")}
        both = VersionInput(version_id="v1", roles=("acquired", "scored"), kind="published", document_id="d",
                            field_states=state, screening_states=state, screening_status="screened")
        self.assertEqual(both.screening_status, "screened")
        with self.assertRaisesRegex(ValidationError, "only an acquired version"):
            VersionInput(version_id="v1", roles=("scored",), kind="preprint", field_states=state)
        with self.assertRaisesRegex(ValidationError, "only the scored version"):
            VersionInput(version_id="v2", roles=("acquired",), kind="published", document_id="d",
                         screening_states=state)


class HandoffDiscrepancyContractTests(TestCase):
    def test_reasons_are_required_sorted_and_unique(self):
        base = dict(study_id="s", version_id="v", field="methods")
        self.assertEqual(HandoffDiscrepancy(**base, reasons=("a", "b")).reasons, ("a", "b"))
        for reasons in ((), ("b", "a"), ("a", "a")):
            with self.subTest(reasons=reasons), self.assertRaises(ValidationError):
                HandoffDiscrepancy(**base, reasons=reasons)


class StudyInputTests(TestCase):
    def test_several_acquired_versions_but_one_scored(self):
        # R12: synthetic fixtures may acquire more than one version of a study.
        scored = VersionInput(version_id="v1", roles=("acquired", "scored"), kind="preprint", document_id="d1")
        other = VersionInput(version_id="v2", roles=("acquired",), kind="published", document_id="d2")
        self.assertEqual(len(StudyInput(study_id="s", versions=(scored, other)).versions), 2)
        with self.assertRaisesRegex(ValidationError, "one scored"):
            StudyInput(study_id="s", versions=(scored, other.model_copy(update={"roles": ("scored",)})))


class SnapshotTests(TestCase):
    def test_identifier_matches_scope_input_and_configuration(self):
        item = snapshot()
        with self.assertRaisesRegex(ValidationError, "snapshot identifier"):
            type(item).model_validate(item.model_dump() | {"config_digest": "config-2"})

    def test_disabled_normalizer_makes_no_model_calls(self):
        with self.assertRaisesRegex(ValidationError, "no model calls"):
            snapshot(usage=ComparisonUsage(model_calls=1))

    def test_edges_must_stay_inside_the_snapshot(self):
        self.assertEqual(len(snapshot(edges=(edge("study-a"),)).edges), 1)
        with self.assertRaisesRegex(ValidationError, "different corpus"):
            snapshot(edges=(edge("study-a", corpus="corpus-2"),))
        with self.assertRaisesRegex(ValidationError, "outside the snapshot"):
            snapshot(edges=(edge("study-z"),))
        with self.assertRaisesRegex(ValidationError, "outside the snapshot"):
            snapshot(rows=(row("benchmark"),), conflicts=(conflict(),))

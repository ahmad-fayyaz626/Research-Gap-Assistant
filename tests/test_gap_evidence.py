"""Exercise the factual boundary of the Engine 2 comparison handoff."""

from unittest import TestCase

from research_gap.contracts import Extraction
from research_gap.understanding.contracts import CheckedField, FieldEvidence, PrincipalResult, validate_gap_evidence


class GapEvidenceTests(TestCase):
    def test_nobody_studied_this_fails_for_unknown_and_rejected_fields(self):
        for label in ("not_stated_in_abstract", "not_found_in_full_text",
                      "source_limited", "rejected_by_verifier"):
            with self.subTest(label=label):
                missing = FieldEvidence(status=label, evidence_level="none", reason="fixture")
                with self.assertRaisesRegex(ValueError, "stated fields"):
                    validate_gap_evidence((missing,), kind="universal_absence")
                with self.assertRaisesRegex(ValueError, "stated fields"):
                    validate_gap_evidence((missing,), kind="scoped_absence")

    def test_abstract_observations_cap_hypothesis_at_tentative(self):
        verified = FieldEvidence(status="stated", evidence_level="verified", support_verdict="fully_supported")
        abstract = FieldEvidence(status="stated", evidence_level="abstract")
        self.assertEqual(validate_gap_evidence((abstract, verified), kind="hypothesis"), "tentative")
        self.assertEqual(validate_gap_evidence((verified,), kind="hypothesis"), "verified_basis")
        with self.assertRaisesRegex(ValueError, "universal absence"):
            validate_gap_evidence((verified,), kind="universal_absence")

    def test_scoped_absence_requires_verified_explicit_negative(self):
        evidence = FieldEvidence(status="stated", evidence_level="verified", support_verdict="fully_supported")
        negative = CheckedField(evidence=evidence, extraction=Extraction(
            study_id="study", field="metrics", status="explicit_negative",
            value="The authors did not measure power.", evidence_ids=("quote",), examined_passage_ids=("quote",)))
        with self.assertRaisesRegex(ValueError, "explicit negative"):
            validate_gap_evidence((evidence,), kind="scoped_absence")
        self.assertEqual(validate_gap_evidence((evidence,), kind="scoped_absence", explicit_negative=negative),
                         "verified_basis")

    def test_principal_result_kind_and_legacy_empty_slot(self):
        stated = {"status": "stated", "evidence_level": "abstract", "quote": "Compute decreased by 50%."}
        self.assertEqual(PrincipalResult(value="Compute decreased", magnitude="50%", **stated).kind, "quantitative")
        self.assertEqual(PrincipalResult(value="Compute decreased", **stated).kind, "qualitative")
        self.assertEqual(PrincipalResult(status="source_limited", evidence_level="none").kind, "none")

    def test_engine3_can_call_guard_on_handoff_record(self):
        from research_gap.understanding.field_profiles import PaperHandoff

        evidence = FieldEvidence(status="not_stated_in_abstract", evidence_level="abstract", reason="fixture")
        paper = PaperHandoff(study_id="study", version_id="v1", acquired_version_id=None,
                             version_mismatch=False, next_stage="none", screening_status="screened",
                             full_text_availability="not_checked", index_status="not_run",
                             verified_claim_count=0, evidence_level="abstract", fields={"metrics": evidence})
        with self.assertRaisesRegex(ValueError, "stated fields"):
            paper.validate_gap(("metrics",), kind="universal_absence")

    def test_partial_and_legacy_verdicts_cannot_support_verified_gaps(self):
        legacy = FieldEvidence(status="stated", evidence_level="verified")
        partial = legacy.model_copy(update={"support_verdict": "partially_supported"})
        self.assertEqual(validate_gap_evidence((legacy,), kind="hypothesis"), "tentative")
        with self.assertRaisesRegex(ValueError, "stated fields"):
            validate_gap_evidence((partial,), kind="hypothesis")

"""Decision B gate rules (final plan §7.1, R2, R7, R11), unit by unit and against the frozen scenarios."""

from unittest import TestCase

from research_gap.comparison.claim_gate import (challenged_negatives, gate_on_demand, gate_strategy_claim,
                                                handoff_discrepancies)
from research_gap.comparison.contracts import CitedSpan, StudyInput, VersionInput
from research_gap.contracts import Passage
from research_gap.understanding.claim_support import ClauseSpan, ClauseSupport
from research_gap.understanding.on_demand import EvidenceResult
from research_gap.understanding.strategy_contracts import CheckedClaim, ProposedClaim, Qualifier

from .seed import direct_strategy_claims, engine2_version, load_dataset, seeded_inputs

QUOTE = "Median latency was 12 ms on a Raspberry Pi 4."
SCOPE = dict(study_id="s", version_id="v1", document_id="d")


def passage(identifier="p1", *, study="s", document="d"):
    return Passage(id=identifier, study_id=study, document_id=document, page=1, start=0, end=len(QUOTE), quote=QUOTE)


def cited(item: Passage, resolved=True, kind="analysis_slice"):
    return CitedSpan(evidence_id=item.id, kind=kind, study_id=item.study_id, version_id="v1",
                     document_id=item.document_id, page=item.page, start=item.start, end=item.end,
                     quote=item.quote, resolved=resolved)


def clauses(identifier="p1"):
    return (ClauseSupport(claim=QUOTE, spans=(ClauseSpan(passage_id=identifier, quote=QUOTE, qualifier=None),)),)


def checked(*, verdict="fully_supported", citations=None, clause=True, conflicts=(), polarity="positive",
            claim_id="c1", field="metrics", value=QUOTE):
    citations = (passage(),) if citations is None else citations
    assertion = ProposedClaim(subject="latency", attribute="median", value=value,
                              qualifiers=(Qualifier(name="metric", value="latency"),),
                              polarity=polarity, evidence_ids=("p1",))
    return CheckedClaim(id=claim_id, field=field, assertion=assertion, verdict=verdict, citations=citations,
                        origins=("fixture",), observations=(), possible_conflicts=conflicts,
                        clause_support=clauses() if clause else ())


def gate(claim, codes=None, *, identity=True):
    spans = tuple(cited(item, resolved=(codes or {}).get(item.id) is None) for item in claim.citations)
    return gate_strategy_claim(claim, **SCOPE, citations=spans,
                               citation_codes=tuple((codes or {}).get(item.id) for item in claim.citations),
                               profile_identity_ok=identity, analysis_corpus_id="corpus")


def result(*, status="verified", verdict="fully_supported", claim=QUOTE, citations=None, clause=True,
           key="pinned", version="v1", request="od1", field="metrics", uncovered=()):
    citations = (passage("ip1"),) if citations is None else citations
    return EvidenceResult(study_id="s", version_id=version, request_id=request, status=status, claim=claim,
                          citations=citations, verdict=verdict, field=field, index_config_key=key,
                          clause_support=clauses("ip1") if clause else (), uncovered_parts=uncovered)


def gate_result(item, codes=None):
    spans = tuple(cited(p, resolved=(codes or {}).get(p.id) is None, kind="index_passage") for p in item.citations)
    return gate_on_demand(item, **SCOPE, citations=spans,
                          citation_codes=tuple((codes or {}).get(p.id) for p in item.citations), pinned_key="pinned")


class StrategyClaimGateTests(TestCase):
    def test_complete_claim_is_verified_with_mapped_polarity(self):
        record = gate(checked())
        self.assertEqual((record.tier, record.tier_reasons, record.polarity), ("verified", (), "supported"))
        self.assertEqual(gate(checked(polarity="explicit_negative")).polarity, "explicit_negative")

    def test_each_quality_failure_is_unverified_with_its_code(self):
        cases = {
            "legacy_supported_verdict": checked(verdict="supported"),
            "verdict_partially_supported": checked(verdict="partially_supported"),
            "verdict_insufficient": checked(verdict="insufficient"),
            "verdict_contradicted": checked(verdict="contradicted"),
            "verdict_unavailable": checked(verdict="unavailable"),
            "missing_clause_support": checked(clause=False),
            "missing_citations": checked(citations=()),
            "possible_conflicts": checked(conflicts=("c2",)),
        }
        for code, claim in cases.items():
            with self.subTest(code):
                record = gate(claim)
                self.assertEqual((record.tier, record.tier_reasons), ("unverified", (code,)))

    def test_each_integrity_failure_is_audit_only(self):
        for code in ("citation_unresolved", "citation_missing_record", "scope_mismatch"):
            with self.subTest(code):
                record = gate(checked(), {"p1": code})
                self.assertEqual((record.tier, record.tier_reasons), ("audit_only", (code,)))
                self.assertFalse(record.citations[0].resolved)
        record = gate(checked(), identity=False)
        self.assertEqual((record.tier, record.tier_reasons), ("audit_only", ("profile_identity_mismatch",)))

    def test_every_failed_check_is_listed_sorted_and_integrity_wins(self):
        record = gate(checked(verdict="supported", clause=False, conflicts=("c2",)), {"p1": "citation_unresolved"})
        self.assertEqual(record.tier, "audit_only")
        self.assertEqual(record.tier_reasons, ("citation_unresolved", "legacy_supported_verdict",
                                               "missing_clause_support", "possible_conflicts"))

    def test_one_bad_citation_among_good_ones_fails_the_claim(self):
        claim = checked(citations=(passage("p1"), passage("p2")))
        self.assertEqual(gate(claim, {"p2": "citation_missing_record"}).tier_reasons, ("citation_missing_record",))

    def test_resolution_results_must_be_consistent(self):
        claim = checked()
        with self.assertRaisesRegex(ValueError, "resolution result"):
            gate_strategy_claim(claim, **SCOPE, citations=(cited(passage()),), citation_codes=(),
                                profile_identity_ok=True, analysis_corpus_id=None)
        with self.assertRaisesRegex(ValueError, "resolved flag"):
            gate_strategy_claim(claim, **SCOPE, citations=(cited(passage(), resolved=True),),
                                citation_codes=("citation_unresolved",), profile_identity_ok=True,
                                analysis_corpus_id=None)
        with self.assertRaisesRegex(ValueError, "unknown"):
            gate_strategy_claim(claim, **SCOPE, citations=(cited(passage(), resolved=False),),
                                citation_codes=("wrong_index_config",), profile_identity_ok=True,
                                analysis_corpus_id=None)


class OnDemandGateTests(TestCase):
    def test_verified_result_has_no_polarity(self):
        record = gate_result(result())
        self.assertEqual((record.tier, record.polarity, record.origin, record.claim_id),
                         ("verified", None, "on_demand", "od1"))

    def test_unverified_and_unresolved_results_list_every_code(self):
        unverified = gate_result(result(status="evidence_found_unverified", verdict="partially_supported",
                                        clause=False, uncovered=("on device",)))
        self.assertEqual(unverified.tier, "unverified")
        self.assertEqual(unverified.tier_reasons, ("missing_clause_support", "on_demand_evidence_found_unverified",
                                                   "verdict_partially_supported"))
        self.assertIn("uncovered:on device", unverified.engine2_notes)
        unresolved = gate_result(result(status="unresolved", verdict=None, claim=None, citations=(), clause=False))
        self.assertEqual(unresolved.tier_reasons, ("missing_citations", "missing_clause_support",
                                                   "on_demand_unresolved", "verdict_missing"))
        self.assertIsNone(unresolved.value)

    def test_wrong_key_wrong_version_and_bad_citations_are_audit_only(self):
        self.assertEqual(gate_result(result(key="other")).tier_reasons, ("wrong_index_config",))
        self.assertEqual(gate_result(result(version="v2")).tier_reasons, ("scope_mismatch",))
        self.assertEqual(gate_result(result(), {"ip1": "citation_unresolved"}).tier, "audit_only")


class ChallengedNegativeTests(TestCase):
    def negative(self, **overrides):
        return gate(checked(polarity="explicit_negative", claim_id="neg", value="Energy was not measured.",
                            **overrides))

    def test_differing_verified_on_demand_result_challenges_the_negative(self):
        answer = gate_result(result(claim="Energy was 3.2 J.", request="od-energy"))
        self.assertEqual(challenged_negatives((self.negative(), answer)), frozenset({"neg"}))

    def test_no_challenge_without_a_matching_verified_answer(self):
        same_text = gate_result(result(claim="Energy was not measured."))
        other_field = gate_result(result(claim="Energy was 3.2 J.", field="findings"))
        unverified = gate_result(result(status="evidence_found_unverified", verdict="partially_supported",
                                        claim="Energy was 3.2 J.", uncovered=("J",)))
        for name, answer in (("same value", same_text), ("other field", other_field), ("unverified", unverified)):
            with self.subTest(name):
                self.assertEqual(challenged_negatives((self.negative(), answer)), frozenset())
        unverified_negative = gate(checked(polarity="explicit_negative", claim_id="neg", clause=False))
        self.assertEqual(challenged_negatives((unverified_negative, gate_result(result()))), frozenset())


class HandoffDiscrepancyTests(TestCase):
    def study(self, *claims, roles=("acquired", "scored")):
        version = VersionInput(version_id="v1", roles=roles, kind="published", document_id="d")
        return StudyInput(study_id="s", versions=(version,), claims=claims)

    def test_engine2_verified_but_gate_rejected_is_recorded(self):
        tampered = gate(checked(), {"p1": "citation_unresolved"})
        found = handoff_discrepancies(self.study(tampered))
        self.assertEqual([(item.field, item.reasons) for item in found], [("metrics", ("citation_unresolved",))])

    def test_agreement_gives_no_discrepancy(self):
        cases = {
            "both verify": gate(checked()),
            "both reject (no clause evidence)": gate(checked(clause=False)),
            "both reject (legacy verdict)": gate(checked(verdict="supported")),
            "engine 2 skips a mismatched profile": gate(checked(), identity=False),
            "foreign citation fails engine 2's own check": gate(checked(citations=(passage(study="x"),)),
                                                                {"p1": "scope_mismatch"}),
        }
        for name, record in cases.items():
            with self.subTest(name):
                self.assertEqual(handoff_discrepancies(self.study(record)), ())

    def test_a_gate_verified_claim_with_the_same_value_covers_the_field(self):
        tampered = gate(checked(claim_id="c1"), {"p1": "citation_unresolved"})
        sound = gate(checked(claim_id="c2"))
        self.assertEqual(handoff_discrepancies(self.study(tampered, sound)), ())

    def test_only_the_scored_versions_profile_is_compared(self):
        tampered = gate(checked(), {"p1": "citation_unresolved"})
        self.assertEqual(handoff_discrepancies(self.study(tampered, roles=("acquired",))), ())


class FrozenScenarioGateTests(TestCase):
    """Every Engine 2-shaped scenario, seeded through Engine 2's write paths and read back by the
    real adapter, must give exactly the frozen tiers, reasons and handoff discrepancies."""

    @classmethod
    def setUpClass(cls):
        cls.results = seeded_inputs()

    def test_direct_only_scenarios_gate_to_the_frozen_tiers(self):
        # Scenarios Engine 2 cannot store (several analyzed versions, partial parsing), gated
        # directly from clean citations. Integrity failures there need the RC-T07 loader.
        direct = [spec for spec in load_dataset("engine3-scenarios-v2")["scenarios"]
                  if "engine2_seed" not in spec["loaders"]]
        self.assertEqual(len(direct), 9)
        for spec in direct:
            with self.subTest(spec["id"]):
                tiers = {claim_id: [item.tier, list(item.tier_reasons)]
                         for claim_id, item in direct_strategy_claims(spec).items()}
                self.assertEqual(tiers, spec["expected"].get("tiers", {}))

    def test_all_engine2_shaped_scenarios_are_covered(self):
        self.assertEqual(len(self.results), 15)

    def test_tiers_and_reasons_match_the_frozen_expectations(self):
        for scenario_id, (spec, loaded) in self.results.items():
            with self.subTest(scenario_id):
                tiers = {item.claim_id: [item.tier, list(item.tier_reasons)]
                         for study in loaded.studies for item in study.claims}
                self.assertEqual(tiers, spec["expected"].get("tiers", {}))

    def test_handoff_discrepancies_match_the_frozen_expectations(self):
        for scenario_id, (spec, loaded) in self.results.items():
            with self.subTest(scenario_id):
                found = [[item.study_id, item.version_id, item.field, list(item.reasons)]
                         for study in loaded.studies for item in handoff_discrepancies(study)]
                expected = [[study, engine2_version(version), field, reasons]
                            for study, version, field, reasons in spec["expected"].get("handoff_discrepancies") or []]
                self.assertEqual(found, expected)

    def test_sc09_negative_is_challenged_and_sc23_scoped_negative_is_not(self):
        energy = self.results["sc09-challenged-negative"][1].studies[0]
        self.assertEqual(challenged_negatives(energy.claims), frozenset({"sc09-metrics-negative"}))
        mixed = self.results["sc23-scoped-negative-and-subject-only-method"][1].studies[0]
        self.assertEqual(challenged_negatives(mixed.claims), frozenset())

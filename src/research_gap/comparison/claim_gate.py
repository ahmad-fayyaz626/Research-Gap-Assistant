"""Decision B: classify every Engine 2 claim as verified, unverified or audit_only (final plan §7.1).

The gate is pure. The adapter resolves each citation against its stored record and passes the
resulting `CitedSpan`s with one integrity code per citation (`None` when it resolved). Every failed
check is recorded (R7); any integrity failure makes the claim `audit_only`, and any other failure
makes it `unverified`. Nothing is ever promoted.
"""

from collections import defaultdict

from ..understanding.on_demand import EvidenceResult
from ..understanding.strategy_contracts import CheckedClaim
from .contracts import CitedSpan, ClaimRecord, HandoffDiscrepancy, StudyInput, Tier

INTEGRITY_CODES = frozenset(("citation_unresolved", "citation_missing_record", "scope_mismatch",
                             "wrong_index_config", "profile_identity_mismatch"))
CITATION_CODES = frozenset(("citation_unresolved", "citation_missing_record", "scope_mismatch"))
GATE_REVISION = "claim-gate-v1"
POLARITY = {"positive": "supported", "explicit_negative": "explicit_negative"}


def tier_for(reasons: tuple[str, ...]) -> Tier:
    if not reasons:
        return "verified"
    return "audit_only" if INTEGRITY_CODES.intersection(reasons) else "unverified"


def _verdict_reasons(verdict: str | None) -> set[str]:
    if verdict is None:
        return {"verdict_missing"}
    if verdict == "supported":
        return {"legacy_supported_verdict"}
    return set() if verdict == "fully_supported" else {f"verdict_{verdict}"}


def _citation_reasons(citations: tuple[CitedSpan, ...], codes: tuple[str | None, ...]) -> set[str]:
    if len(citations) != len(codes):
        raise ValueError("every citation needs its resolution result")
    found = {code for code in codes if code is not None}
    if not found <= CITATION_CODES:
        raise ValueError("unknown citation integrity code")
    if any(item.resolved != (code is None) for item, code in zip(citations, codes)):
        raise ValueError("a citation's resolved flag must match its integrity code")
    return found


def gate_strategy_claim(claim: CheckedClaim, *, study_id: str, version_id: str, document_id: str,
                        citations: tuple[CitedSpan, ...], citation_codes: tuple[str | None, ...],
                        profile_identity_ok: bool, analysis_corpus_id: str | None,
                        notes: tuple[str, ...] = ()) -> ClaimRecord:
    """Gate one strategy C `CheckedClaim` from the acquired version's saved profile."""
    reasons = _verdict_reasons(claim.verdict)
    if not claim.clause_support:
        reasons.add("missing_clause_support")
    if not claim.citations:
        reasons.add("missing_citations")
    if claim.possible_conflicts:
        reasons.add("possible_conflicts")
    if not profile_identity_ok:
        reasons.add("profile_identity_mismatch")
    reasons |= _citation_reasons(citations, citation_codes)
    ordered = tuple(sorted(reasons))
    assertion = claim.assertion
    observations = tuple(f"observation:{item.origin}:{item.verdict}" for item in claim.observations)
    return ClaimRecord(
        claim_id=claim.id, origin="strategy_C", study_id=study_id, version_id=version_id,
        document_id=document_id, field=claim.field, value=assertion.value, subject=assertion.subject,
        attribute=assertion.attribute, qualifiers=assertion.qualifiers, polarity=POLARITY[assertion.polarity],
        verdict=claim.verdict, clause_support=claim.clause_support, citations=citations,
        possible_conflicts=claim.possible_conflicts, analysis_corpus_id=analysis_corpus_id,
        engine2_notes=(*notes, *observations), tier=tier_for(ordered), tier_reasons=ordered)


def gate_on_demand(result: EvidenceResult, *, study_id: str, version_id: str, document_id: str,
                   citations: tuple[CitedSpan, ...], citation_codes: tuple[str | None, ...],
                   pinned_key: str, notes: tuple[str, ...] = ()) -> ClaimRecord:
    """Gate one saved on-demand `EvidenceResult`. It carries no polarity (claim edges only)."""
    reasons = _verdict_reasons(result.verdict)
    if result.status != "verified":
        reasons.add(f"on_demand_{result.status}")
    if not result.clause_support:
        reasons.add("missing_clause_support")
    if not result.citations:
        reasons.add("missing_citations")
    if result.index_config_key != pinned_key:
        reasons.add("wrong_index_config")
    if (result.study_id, result.version_id) != (study_id, version_id):
        reasons.add("scope_mismatch")
    reasons |= _citation_reasons(citations, citation_codes)
    ordered = tuple(sorted(reasons))
    engine2 = (((f"reason:{result.reason}",) if result.reason else ())
               + tuple(f"uncovered:{part}" for part in result.uncovered_parts))
    return ClaimRecord(
        claim_id=result.request_id, origin="on_demand", study_id=study_id, version_id=version_id,
        document_id=document_id, field=result.field, value=result.claim or None, polarity=None,
        verdict=result.verdict, clause_support=result.clause_support, citations=citations,
        engine2_notes=(*notes, *engine2), tier=tier_for(ordered), tier_reasons=ordered)


def challenged_negatives(claims: tuple[ClaimRecord, ...]) -> frozenset[str]:
    """R2: a verified explicit negative is challenged by a verified on-demand claim in the same
    field and version whose value differs from it (mirrors `field_profiles.py:160-162`)."""
    answers = defaultdict(set)
    for item in claims:
        if item.tier == "verified" and item.origin == "on_demand":
            answers[(item.version_id, item.field)].add(item.value)
    return frozenset(item.claim_id for item in claims
                     if item.tier == "verified" and item.polarity == "explicit_negative"
                     and answers[(item.version_id, item.field)] - {item.value})


def engine2_counts_verified(claim: ClaimRecord, study: StudyInput) -> bool:
    """Engine 2's own filter for strategy C claims (`field_profiles.py:138-141`). It checks the
    verdict, clause support, possible conflicts and each citation's study and document, but it does
    not re-resolve citations. It applies only to the scored version's profile."""
    version = next((item for item in study.versions if item.version_id == claim.version_id), None)
    return (claim.origin == "strategy_C" and version is not None and "scored" in version.roles
            and "acquired" in version.roles and "profile_identity_mismatch" not in claim.tier_reasons
            and claim.verdict == "fully_supported" and bool(claim.clause_support)
            and not claim.possible_conflicts and bool(claim.citations)
            and all((item.study_id, item.document_id) == (study.study_id, claim.document_id)
                    for item in claim.citations))


def handoff_discrepancies(study: StudyInput) -> tuple[HandoffDiscrepancy, ...]:
    """R11: record each `(field, value)` that Engine 2 counts as verified while the gate verifies
    no claim with that field and value. Neither side is followed silently."""
    gated = {(item.version_id, item.field, item.value) for item in study.claims if item.tier == "verified"}
    found = defaultdict(set)
    for item in study.claims:
        if engine2_counts_verified(item, study) and (item.version_id, item.field, item.value) not in gated:
            found[(item.version_id, item.field)].update(item.tier_reasons)
    return tuple(HandoffDiscrepancy(study_id=study.study_id, version_id=version, field=field,
                                    reasons=tuple(sorted(reasons)))
                 for (version, field), reasons in sorted(found.items()))

"""Gap-check routing and distinct-study aggregation (final plan §7.6, Decision F, R9, R14, R15).

Only the scored version's `PaperHandoff.validate_gap` counts as handoff validation. Any other
version is first checked by Engine 3 and is at best `not_handoff_validated`: it can support a
tentative lead but never establish a gap. Engine 3 never calls `validate_gap_evidence` directly.
Everything here reads the immutable snapshot only.
"""

from typing import Iterable, Literal

from ..understanding.contracts import GapClaimKind, ResearchField
from .contracts import ComparisonSnapshot, GapCheck, MatrixRow

GapSupport = Literal["established", "tentative", "insufficient"]
UNIVERSAL_ABSENCE = "paper fields cannot establish universal absence"


def _row(snapshot: ComparisonSnapshot, study_id: str, version_id: str) -> MatrixRow:
    row = next((item for item in snapshot.matrix.rows if item.study_id == study_id), None)
    if row is None or version_id not in {item.version_id for item in row.versions}:
        raise ValueError(f"unknown study or version in this snapshot: {study_id} {version_id}")
    return row


def gap_check(snapshot: ComparisonSnapshot, study_id: str, version_id: str, fields: tuple[ResearchField, ...],
              kind: GapClaimKind) -> GapCheck:
    """Route one gap check to the paper handoff (scored version) or to Engine 3's own checks."""
    fields = tuple(fields)
    row = _row(snapshot, study_id, version_id)
    base = dict(study_id=study_id, version_id=version_id, fields=fields, kind=kind)
    handoff = next((item for item in snapshot.handoffs
                    if (item.study_id, item.version_id) == (study_id, version_id)), None)
    if handoff is not None:
        # R14: Engine 2's filter does not re-resolve citations, so a field the gate disagrees on
        # is rejected even for the scored version (sc07).
        disputed = {item.field for item in snapshot.handoff_discrepancies
                    if (item.study_id, item.version_id) == (study_id, version_id)}
        first = next((field for field in fields if field in disputed), None)
        if first is not None:
            return GapCheck(**base, strength="rejected", validator="paper_handoff",
                            reason=f"handoff_discrepancy:{first}")
        try:
            strength = handoff.validate_gap(fields, kind=kind)
        except ValueError as error:
            return GapCheck(**base, strength="rejected", validator="paper_handoff", reason=str(error))
        return GapCheck(**base, strength=strength, validator="paper_handoff")

    # R15: any other version gets Engine 3's own checks, in this order.
    if kind == "universal_absence":
        return GapCheck(**base, strength="rejected", reason=UNIVERSAL_ABSENCE)
    claims = {field: [item for item in row.cells[field].claims if item.version_id == version_id]
              for field in fields}
    missing = next((field for field in fields if not claims[field]), None)
    if missing is not None:
        return GapCheck(**base, strength="rejected", reason=f"no_verified_claim_in_version:{missing}")
    if kind == "scoped_absence" and not any(item.polarity == "explicit_negative" and not item.challenged
                                            for field in fields for item in claims[field]):
        return GapCheck(**base, strength="rejected",
                        reason=f"no_unchallenged_verified_explicit_negative:{','.join(fields)}")
    reason = ("acquired_version_has_no_paper_handoff" if "scored" not in
              next(item.roles for item in row.versions if item.version_id == version_id)
              else "scored_version_has_no_paper_handoff")
    return GapCheck(**base, strength="not_handoff_validated", reason=reason)


def aggregate_gap_support(checks: Iterable[GapCheck]) -> GapSupport:
    """R9: `established` needs at least two distinct studies with `verified_basis` and no
    contributor that is rejected, tentative or not handoff-validated. Two versions of one study
    count as one study."""
    checks = list(checks)
    if not any(item.strength != "rejected" for item in checks):
        return "insufficient"
    verified = {item.study_id for item in checks if item.strength == "verified_basis"}
    if len(verified) >= 2 and all(item.strength == "verified_basis" for item in checks):
        return "established"
    return "tentative"

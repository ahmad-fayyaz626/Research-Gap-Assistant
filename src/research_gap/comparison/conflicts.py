"""Conflict pairs between studies (final plan §7.5, Decision E).

A pair is never an asserted contradiction (`contradiction_asserted` is always False). Engine 3
records two kinds:

- `coverage_contrast`: one study states it did not cover something (an explicit negative in
  methods, datasets, metrics or limitations) that another study reports, in a shared context;
- `finding_polarity_opposition`: two studies report findings of opposite polarity on a shared
  metric. It always requires review.

Only verified, unchallenged strategy C claims without `duplicate_of` can be a side. Claims of one
study never pair (that is `cross_version_tension`), and magnitudes are never compared.
"""

from collections import defaultdict
from typing import Iterable

from ..acquisition.repository import stable_key
from .claim_gate import challenged_negatives
from .contracts import ClaimRecord, ComparisonInput, ComparisonMatrix, ConflictPair, NormalizedLabel

CONFLICT_REVISION = "conflicts-v1"
COVERAGE_FIELDS = {"methods": "method", "datasets": "dataset", "metrics": "metric", "limitations": None}
ENTITY_DIMENSIONS = ("method", "dataset", "metric")
NOT_ASSERTED = "The statements are not asserted to contradict each other."


def _sides(data: ComparisonInput, matrix: ComparisonMatrix) -> list[ClaimRecord]:
    duplicates = {item.claim_id for row in matrix.rows for cell in row.cells.values() for item in cell.claims
                  if item.duplicate_of is not None}
    challenged = frozenset().union(*(challenged_negatives(study.claims) for study in data.studies))
    return [item for study in data.studies for item in study.claims
            if item.tier == "verified" and item.origin == "strategy_C" and item.polarity is not None
            and item.claim_id not in duplicates and item.claim_id not in challenged]


def _shared(a: dict, b: dict, dimension: str) -> set[str]:
    return a.get(dimension, set()) & b.get(dimension, set())


def _compatible(a: dict, b: dict, dimension: str) -> bool:
    """If both claims state this dimension, they must share a value."""
    return not (a.get(dimension) and b.get(dimension)) or bool(_shared(a, b, dimension))


def _pair(kind: str, dimension: str, negative: ClaimRecord, other: ClaimRecord, labels: dict, *,
          review: bool, ambiguous: bool) -> ConflictPair:
    a, b = labels[negative.claim_id], labels[other.claim_id]
    context = tuple(sorted(f"{name}:{value}" for name in a for value in _shared(a, b, name)))
    complete = bool(a.get("condition")) and bool(b.get("condition")) and (
        bool(a.get("dataset")) == bool(b.get("dataset")))
    shown = ", ".join(context)
    if kind == "coverage_contrast":
        reason = (f"Study {negative.study_id} states it did not cover [{shown}]; study {other.study_id} "
                  f"reports it. {NOT_ASSERTED}")
    else:
        reason = (f"Studies {negative.study_id} and {other.study_id} report findings of opposite polarity on "
                  f"[{shown}]; comparability needs review. {NOT_ASSERTED}")
    if ambiguous:
        reason += " The two studies are an ambiguous match and may be the same work."
    return ConflictPair(
        conflict_id=stable_key(kind, *sorted((negative.claim_id, other.claim_id))), kind=kind, dimension=dimension,
        normalized_context=context, study_a=negative.study_id, study_b=other.study_id,
        version_a=negative.version_id, version_b=other.version_id, claim_a=negative.claim_id,
        claim_b=other.claim_id, evidence_a=negative.evidence_ids, evidence_b=other.evidence_ids, reason=reason,
        requires_review=review or ambiguous, context_complete=complete)


def _coverage_dimension(negative: ClaimRecord, a: dict, b: dict) -> str | None:
    """The negative field's entity dimension if shared; for limitations, the first shared one."""
    wanted = COVERAGE_FIELDS[negative.field]
    for dimension in ((wanted,) if wanted else ENTITY_DIMENSIONS):
        if _shared(a, b, dimension):
            return dimension
    return None


def detect_conflicts(data: ComparisonInput, matrix: ComparisonMatrix,
                     labels: Iterable[NormalizedLabel]) -> tuple[ConflictPair, ...]:
    """Every conflict pair for one corpus, sorted by `conflict_id` and deduplicated."""
    sides = _sides(data, matrix)
    contexts = defaultdict(lambda: defaultdict(set))
    eligible = {item.claim_id for item in sides}
    for label in labels:
        if label.anchor_claim_id in eligible:
            contexts[label.anchor_claim_id][label.dimension].add(label.canonical)
    ambiguous = {(study.study_id, other) for study in data.studies for other in study.ambiguous_with}
    pairs = {}
    for negative in sides:
        if negative.polarity != "explicit_negative":
            continue
        a = contexts[negative.claim_id]
        for other in sides:
            if other.study_id == negative.study_id:
                continue
            b = contexts[other.claim_id]
            flagged = (negative.study_id, other.study_id) in ambiguous
            if (other.polarity == "supported" and negative.field in COVERAGE_FIELDS
                    and (dimension := _coverage_dimension(negative, a, b))
                    and (not a.get("condition") or _shared(a, b, "condition"))
                    and _compatible(a, b, "dataset")):
                pair = _pair("coverage_contrast", dimension, negative, other, contexts, review=False,
                             ambiguous=flagged)
            elif (other.polarity == "supported" and negative.field == other.field == "findings"
                  and _shared(a, b, "metric") and _compatible(a, b, "dataset") and _compatible(a, b, "condition")):
                pair = _pair("finding_polarity_opposition", "metric", negative, other, contexts, review=True,
                             ambiguous=flagged)
            else:
                continue
            pairs[pair.conflict_id] = pair
    return tuple(pairs[key] for key in sorted(pairs))

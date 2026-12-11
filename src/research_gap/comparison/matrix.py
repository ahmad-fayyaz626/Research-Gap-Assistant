"""The study matrix: version folding, cell status mapping and the unknown summary (final plan §7.3).

One row per study and one cell per research field. A cell is factual only when the field has a
`verified` claim; its status is the polarity of the primary claim. Otherwise, when the scored
version's abstract screening states the field with a resolved span, the cell is `abstract_stated`
(decision G): it shows the abstract value and span, labelled as abstract evidence, and carries no
claim or label. Otherwise the cell keeps Engine 2's unknown state (`unreported`,
`insufficient_evidence` or `unavailable`) and carries no claim, value, label or evidence. Nothing
here reads free text or promotes a claim.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from ..understanding.contracts import FIELDS, EvidenceLevel, FieldEvidence, ResearchField
from .claim_gate import challenged_negatives
from .contracts import (ABSTRACT_STATUS, FACTUAL_STATUSES, CellClaim, ClaimRecord, ComparisonInput, ComparisonMatrix,
                        MatrixCell, MatrixRow, NormalizedLabel, RowVersion, ScreeningObservation, StudyInput,
                        UnknownSummary, VersionInput)
from .normalizer import canonical_key

MATRIX_REVISION = "matrix-v2"

# Where an unknown state came from. An acquired-version profile outranks abstract screening, which
# outranks a source nobody analyzed, which outranks having no material at all (§7.3).
_FROM_PROFILE, _FROM_SCREENING, _FROM_TEXT, _FROM_NOTHING = range(4)


def version_rank(version: VersionInput) -> tuple[bool, bool]:
    """Published before preprint: peer-reviewed first, then a published kind, then the rest."""
    return (version.peer_reviewed is not True, version.kind != "published")


def _preference(version: VersionInput) -> tuple:
    return (*version_rank(version), "scored" not in version.roles, version.version_id)


def display_version(study: StudyInput) -> VersionInput:
    """The peer-reviewed version; else a published one; else the scored version (§7.3)."""
    groups = ([item for item in study.versions if item.peer_reviewed is True],
              [item for item in study.versions if item.kind == "published"],
              [item for item in study.versions if "scored" in item.roles],
              list(study.versions))
    group = next(item for item in groups if item)
    return min(group, key=lambda item: ("scored" not in item.roles, item.version_id))


def has_text(version: VersionInput) -> bool:
    """The version's acquired source has readable text (an abstract, or parsed full text)."""
    return version.availability == "abstract_only" or (
        version.availability == "full_text" and version.parsing in {"parsed", "partial"})


@dataclass(frozen=True)
class _State:
    """The unknown status that one version alone gives a field."""

    status: str
    source: int
    reason: str | None = None
    examined: tuple[str, ...] = ()
    field_state: FieldEvidence | None = None
    evidence_level: EvidenceLevel | None = None


def _unavailable_reason(version: VersionInput) -> str:
    if version.availability == "metadata_only":
        return "metadata_only"
    if version.parsing == "failed":
        return "parsing_failed"
    if "acquired" not in version.roles:
        return "version_not_acquired"
    if version.source_reason:
        return version.source_reason
    return f"profile_{version.profile_status}" if version.profile_status else "no_source_text"


def version_state(version: VersionInput, field: ResearchField) -> _State:
    """Status mapping rows 2-9 for one version of a field with no verified claim. The first
    matching row wins."""
    extraction = version.extractions.get(field)
    label = version.field_states.get(field)
    if extraction is not None:
        if extraction.status in FACTUAL_STATUSES:                                   # row 2
            return _State("insufficient_evidence", _FROM_PROFILE, "claim_not_fully_verified")
        if extraction.status == "unreported":                                       # row 3
            examined = tuple(dict.fromkeys(extraction.examined_passage_ids))
            if not examined:
                # Fail closed: "unreported" must name the material examined (RC-04).
                return _State("insufficient_evidence", _FROM_PROFILE, "unreported_without_examined_passages")
            return _State("unreported", _FROM_PROFILE, None, examined,
                          label, label.evidence_level if label else None)
        if label is not None and label.status == "rejected_by_verifier":           # row 4
            return _State("insufficient_evidence", _FROM_PROFILE, label.reason or "rejected_by_verifier",
                          (), label, label.evidence_level)
        return _State("insufficient_evidence", _FROM_PROFILE,                      # row 5
                      (label.reason if label else None) or "source_limited")
    screening = version.screening_states.get(field)
    if screening is not None:
        if screening.status == "stated":                                            # row 6
            return _State("insufficient_evidence", _FROM_SCREENING, "screening_observation_unverified")
        if screening.status == "not_stated_in_abstract":                            # row 7
            return _State("insufficient_evidence", _FROM_SCREENING, "not_captured_in_abstract_screening")
        return _State("insufficient_evidence", _FROM_SCREENING,                    # row 8
                      screening.reason or screening.status)
    if has_text(version):                                                           # row 8
        return _State("insufficient_evidence", _FROM_TEXT,
                      "not_selected_for_screening" if version.screening_status == "not_selected"
                      else "screening_not_run")
    return _State("unavailable", _FROM_NOTHING, _unavailable_reason(version))      # row 9


def _base(study: StudyInput, field: ResearchField) -> dict:
    return dict(
        study_id=study.study_id, field=field,
        audit_claim_ids=tuple(sorted(item.claim_id for item in study.claims
                                     if item.field == field and item.tier != "verified")),
        observations=tuple(sorted((item for item in study.observations if item.field == field),
                                  key=lambda item: (item.version_id, item.span.start, item.span.evidence_id))))


def _unknown_cell(study: StudyInput, field: ResearchField) -> MatrixCell:
    states = {item.version_id: version_state(item, field) for item in study.versions}
    chosen_id = min(states, key=lambda key: (states[key].source, _preference(study.version(key))))
    state = states[chosen_id]
    return MatrixCell(
        **_base(study, field), status=state.status, reason=state.reason, examined_passage_ids=state.examined,
        field_state=state.field_state, evidence_level=state.evidence_level,
        version_states={key: value.status for key, value in sorted(states.items())} if len(states) > 1 else {})


def abstract_observations(study: StudyInput, field: ResearchField) -> tuple[ScreeningObservation, ...]:
    """Decision G: the field's resolved abstract statements of the scored version, when the field has
    no verified claim. These, and only these, become an `abstract_stated` cell and abstract edges."""
    if any(item.field == field and item.tier == "verified" for item in study.claims):
        return ()
    scored = {item.version_id for item in study.versions if "scored" in item.roles}
    return tuple(sorted((item for item in study.observations
                         if item.field == field and item.version_id in scored and item.span.resolved
                         and item.span.kind == "abstract_span"),
                        key=lambda item: (item.version_id, item.span.start, item.span.evidence_id)))


def _abstract_cell(study: StudyInput, field: ResearchField,
                   observations: tuple[ScreeningObservation, ...]) -> MatrixCell:
    version_id = observations[0].version_id
    states = {}
    if len(study.versions) > 1:
        states = {item.version_id: ABSTRACT_STATUS if item.version_id == version_id
                  else version_state(item, field).status for item in study.versions}
    # The cell shows exactly the statements it rests on.
    return MatrixCell(
        **(_base(study, field) | {"observations": observations}), status=ABSTRACT_STATUS, version_id=version_id,
        original_values=tuple(item.value for item in observations),
        evidence_ids=tuple(sorted({item.span.evidence_id for item in observations})),
        evidence_level="abstract", version_states=dict(sorted(states.items())))


def _chosen_by_engine2(claim: ClaimRecord, version: VersionInput) -> bool:
    """Engine 2 records its chosen claim as the profile field's value (`field_profiles.py:146`)."""
    extraction = version.extractions.get(claim.field)
    return (claim.origin == "strategy_C" and extraction is not None
            and extraction.status in FACTUAL_STATUSES and extraction.value == claim.value)


def _polarity(claim: ClaimRecord) -> str:
    # An on-demand result has no polarity; its node is the verified statement itself (§7.4).
    return claim.polarity or "supported"


def _factual_cell(study: StudyInput, field: ResearchField, verified: list[ClaimRecord],
                  challenged: frozenset[str], labels: dict[str, list[NormalizedLabel]]) -> MatrixCell:
    def key(claim: ClaimRecord) -> tuple:
        version = study.version(claim.version_id)
        return (*version_rank(version), not _chosen_by_engine2(claim, version), claim.claim_id)

    negatives = [item for item in verified if item.claim_id in challenged]
    candidates = [item for item in verified if item.claim_id not in challenged]
    if negatives:
        # R2: the challenging result becomes primary and the challenged negative stays non-primary.
        candidates = [item for item in candidates if item.origin == "on_demand" and any(
            other.version_id == item.version_id and other.value != item.value for other in negatives)]
    if not candidates:
        raise ValueError("a field with verified claims has no claim eligible to be primary")
    primary = min(candidates, key=key)

    # Verified claims with the same polarity and canonical value in different versions are one
    # statement: the preferred one represents the group and the others point to it.
    duplicate_of: dict[str, str] = {}
    groups = defaultdict(list)
    for item in verified:
        if item.claim_id not in challenged:
            groups[(_polarity(item), canonical_key(item.value))].append(item)
    for members in groups.values():
        if len({item.version_id for item in members}) > 1:
            representative = min(members, key=key)
            duplicate_of.update((item.claim_id, representative.claim_id) for item in members
                                if item.version_id != representative.version_id)

    ordered = [primary, *sorted((item for item in verified if item is not primary),
                                key=lambda item: (item.version_id, item.claim_id))]
    claims = tuple(CellClaim(claim_id=item.claim_id, version_id=item.version_id, polarity=_polarity(item),
                             value=item.value, evidence_ids=item.evidence_ids, primary=item is primary,
                             duplicate_of=duplicate_of.get(item.claim_id), challenged=item.claim_id in challenged)
                   for item in ordered)
    tension = any(a.version_id != b.version_id and a.polarity != b.polarity for a in claims for b in claims)
    return MatrixCell(
        **_base(study, field), status=_polarity(primary), version_id=primary.version_id,
        original_values=tuple(item.value for item in ordered),
        normalized_labels=tuple(sorted((label for item in ordered for label in labels.get(item.claim_id, ())),
                                       key=lambda label: label.label_id)),
        evidence_ids=tuple(sorted({evidence for item in claims for evidence in item.evidence_ids})),
        claims=claims, challenged=bool(negatives), cross_version_tension=tension)


def build_row(study: StudyInput, labels: dict[str, list[NormalizedLabel]] | None = None) -> MatrixRow:
    labels = labels or {}
    challenged = challenged_negatives(study.claims)
    cells = {}
    for field in FIELDS:
        verified = [item for item in study.claims if item.field == field and item.tier == "verified"]
        observed = abstract_observations(study, field)
        cells[field] = (_factual_cell(study, field, verified, challenged, labels) if verified
                        else _abstract_cell(study, field, observed) if observed
                        else _unknown_cell(study, field))
    display = display_version(study)
    ranked = sorted(study.versions, key=_preference)
    return MatrixRow(
        study_id=study.study_id, display_version_id=display.version_id,
        title=display.title or next((item.title for item in ranked if item.title), None),
        versions=tuple(RowVersion(version_id=item.version_id, roles=item.roles)
                       for item in sorted(study.versions, key=lambda item: item.version_id)),
        ambiguous_with=study.ambiguous_with,
        availability=display.availability or next((item.availability for item in ranked if item.availability), None),
        cells=cells)


def _label_index(data: ComparisonInput, labels: Iterable[NormalizedLabel]) -> dict[str, list[NormalizedLabel]]:
    verified = {item.claim_id for study in data.studies for item in study.claims if item.tier == "verified"}
    index = defaultdict(list)
    for label in labels:
        if label.anchor_claim_id not in verified:
            raise ValueError(f"label {label.label_id} is not anchored to a verified claim")
        index[label.anchor_claim_id].append(label)
    return index


def build_matrix(data: ComparisonInput, labels: Iterable[NormalizedLabel] = ()) -> ComparisonMatrix:
    """One row per corpus study. `labels` are the anchored labels of verified claims (§7.2)."""
    corpus = set(data.document_ids)
    for study in data.studies:
        if not any(item.document_id in corpus for item in study.versions):
            raise ValueError(f"study {study.study_id} has no document in the corpus")
    index = _label_index(data, labels)
    return ComparisonMatrix(rows=tuple(build_row(study, index)
                                       for study in sorted(data.studies, key=lambda item: item.study_id)))


def unknown_summary(data: ComparisonInput, matrix: ComparisonMatrix) -> UnknownSummary:
    """Count unknown cells, studies without usable sources, and versions whose verified evidence has
    no paper handoff (R10: only the scored version is handoff-validated)."""
    counts = defaultdict(int)
    for row in matrix.rows:
        for cell in row.cells.values():
            counts[cell.status] += 1
    metadata_only = failed = 0
    for study in data.studies:
        acquired = [item for item in study.versions if "acquired" in item.roles]
        metadata_only += bool(acquired) and all(item.availability == "metadata_only" for item in acquired)
        failed += bool(acquired) and all(item.parsing == "failed" for item in acquired)
    unvalidated = {(item.study_id, item.version_id) for study in data.studies for item in study.claims
                   if item.tier == "verified" and "scored" not in study.version(item.version_id).roles}
    return UnknownSummary(unreported=counts["unreported"], insufficient_evidence=counts["insufficient_evidence"],
                          unavailable=counts["unavailable"], metadata_only_studies=metadata_only,
                          failed_studies=failed, not_handoff_validated_versions=len(unvalidated))

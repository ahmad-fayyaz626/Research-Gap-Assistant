"""Engine 3 comparison contracts.

Every factual output must trace to a verified claim with resolved evidence. Unknown states carry
no claims, values or evidence. Collections that reach a stored payload must already be in a
deterministic order, so the validators reject unsorted input instead of silently sorting it.
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..acquisition.repository import stable_key
from ..contracts import Contract, Extraction, SourceText, Text
from ..understanding.claim_support import ClauseSupport
from ..understanding.contracts import FIELDS, EvidenceLevel, FieldEvidence, GapClaimKind, ResearchField
from ..understanding.field_profiles import PaperHandoff
from ..understanding.strategy_contracts import Qualifier, Verdict

Tier = Literal["verified", "unverified", "audit_only"]
Polarity = Literal["supported", "explicit_negative"]
CellStatus = Literal["supported", "explicit_negative", "abstract_stated", "unreported", "insufficient_evidence",
                     "unavailable"]
FACTUAL_STATUSES: frozenset[str] = frozenset(("supported", "explicit_negative"))
# Decision G (decision-first DF-05): a resolved abstract screening statement of the scored version,
# shown as abstract evidence. It is neither factual nor unknown and never reaches labels, counts,
# conflicts or an established gap.
ABSTRACT_STATUS = "abstract_stated"
EdgeTier = Literal["verified", "abstract"]
UNKNOWN_STATUSES: frozenset[str] = frozenset(("unreported", "insufficient_evidence", "unavailable"))
# `missing_record`: a citation whose stored record exists in neither evidence namespace. Its kind
# cannot be known, so it is named as missing instead of guessed; it is never resolved.
EvidenceKind = Literal["analysis_slice", "index_passage", "abstract_span", "missing_record"]
ClaimOrigin = Literal["strategy_C", "on_demand"]
VersionRole = Literal["scored", "acquired"]
LabelDimension = Literal["method", "dataset", "metric", "condition"]
NormalizationRule = Literal["deterministic", "alias_table", "model_proposed"]
NodeKind = Literal["study", "claim", "method", "dataset", "metric"]
Relation = Literal["ADDRESSES", "USES_METHOD", "EVALUATED_ON", "MEASURES", "REPORTS_FINDING", "REPORTS_LIMITATION"]
ConflictKind = Literal["coverage_contrast", "finding_polarity_opposition"]
GapStrength = Literal["verified_basis", "tentative", "rejected", "not_handoff_validated"]
CountDimension = Literal["method", "dataset", "metric", "problem", "combination"]


def abstract_claim_id(study_id: str, field: str) -> str:
    """The claim node of one field's abstract statement. A study has one scored version, so the
    study and field identify it; the edge carries the exact version."""
    return f"abstract:{study_id}:{field}"


def snapshot_key(session_id: str, job_id: str, corpus_id: str, input_digest: str, config_digest: str) -> str:
    """Decision D: a snapshot is identified by its scope, its Engine 2 input and its configuration."""
    return stable_key(session_id, job_id, corpus_id, input_digest, config_digest)


def _sorted_unique(values: tuple, name: str) -> None:
    if list(values) != sorted(set(values)):
        raise ValueError(f"{name} must be sorted and unique")


def _unique(values, name: str) -> None:
    values = list(values)
    if len(values) != len(set(values)):
        raise ValueError(f"duplicate {name}")


class CitedSpan(Contract):
    """One citation in either Engine 2 evidence namespace, or an abstract screening span."""

    evidence_id: Text
    kind: EvidenceKind
    study_id: Text
    version_id: Text
    document_id: Text | None = None
    page: int | None = Field(default=None, ge=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    quote: SourceText
    representation_id: Text | None = None
    region_id: Text | None = None
    resolved: bool

    @model_validator(mode="after")
    def check_span(self) -> Self:
        # An unresolved citation is kept only for audit, so its stored offsets may be inconsistent.
        if self.resolved and not (self.start < self.end and len(self.quote) == self.end - self.start):
            raise ValueError("a resolved citation must cover exactly its quoted characters")
        if self.kind == "abstract_span" and self.page is not None:
            raise ValueError("an abstract span has no page")
        if self.kind == "missing_record" and self.resolved:
            raise ValueError("a citation without a stored record cannot be resolved")
        if self.kind != "abstract_span" and self.document_id is None:
            raise ValueError("a stored citation requires its document")
        return self


class ClaimRecord(Contract):
    """An Engine 2 claim with the Engine 3 gate result. Only `verified` claims can become facts."""

    claim_id: Text
    origin: ClaimOrigin
    study_id: Text
    version_id: Text
    document_id: Text
    field: ResearchField
    value: SourceText | None = None
    subject: str | None = None
    attribute: str | None = None
    qualifiers: tuple[Qualifier, ...] = ()
    polarity: Polarity | None = None
    verdict: Verdict | None = None
    clause_support: tuple[ClauseSupport, ...] = ()
    citations: tuple[CitedSpan, ...] = ()
    possible_conflicts: tuple[str, ...] = ()
    analysis_corpus_id: str | None = None
    engine2_notes: tuple[str, ...] = ()
    tier: Tier
    tier_reasons: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_tier(self) -> Self:
        if self.tier != "verified":
            if not self.tier_reasons:
                raise ValueError("a claim that is not verified must record why")
            return self
        if self.tier_reasons:
            raise ValueError("a verified claim cannot carry rejection reasons")
        if self.verdict != "fully_supported" or not self.value:
            raise ValueError("a verified claim requires a fully supported value")
        if not self.clause_support:
            raise ValueError("a verified claim requires clause evidence")
        if not self.citations or not all(item.resolved for item in self.citations):
            raise ValueError("a verified claim requires resolved citations")
        if any(item.kind == "abstract_span" for item in self.citations):
            raise ValueError("abstract screening spans cannot verify a claim")
        if any((item.study_id, item.version_id, item.document_id)
               != (self.study_id, self.version_id, self.document_id) for item in self.citations):
            raise ValueError("a verified claim's citations must match its study, version and document")
        if self.possible_conflicts:
            raise ValueError("a claim with possible conflicts cannot be verified")
        if self.origin == "strategy_C" and self.polarity is None:
            raise ValueError("a verified strategy C claim requires a polarity")
        if self.origin == "on_demand" and self.polarity is not None:
            raise ValueError("on-demand results carry no polarity")
        _unique((item.evidence_id for item in self.citations), "citation")
        return self

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(sorted({item.evidence_id for item in self.citations}))


class ScreeningObservation(Contract):
    """An abstract screening statement. It is shown as an observation and is never factual."""

    study_id: Text
    version_id: Text
    field: ResearchField
    value: SourceText
    span: CitedSpan

    @model_validator(mode="after")
    def check_span(self) -> Self:
        if self.span.kind != "abstract_span":
            raise ValueError("a screening observation must cite an abstract span")
        if (self.span.study_id, self.span.version_id) != (self.study_id, self.version_id):
            raise ValueError("a screening span must match its study and version")
        return self


class VersionInput(Contract):
    """Everything Engine 2 recorded about one paper version of one study."""

    version_id: Text
    roles: tuple[VersionRole, ...] = Field(min_length=1)
    kind: Literal["preprint", "published", "unknown"]
    peer_reviewed: bool | None = None
    title: str | None = None
    document_id: str | None = None
    availability: Literal["full_text", "abstract_only", "metadata_only"] | None = None
    parsing: Literal["parsed", "partial", "failed", "not_attempted"] | None = None
    source_reason: str | None = None
    index_status: str | None = None
    profile_status: Literal["complete", "partial", "unavailable"] | None = None
    evidence_source: Literal["full_text", "partial_full_text", "abstract", "none"] | None = None
    # Strategy C profile labels and extractions (acquired role, only when the profile identity is valid).
    field_states: dict[ResearchField, FieldEvidence] = Field(default_factory=dict)
    extractions: dict[ResearchField, Extraction] = Field(default_factory=dict)
    # Abstract screening of this version (scored role). Kept apart from the profile labels.
    screening_status: Literal["screened", "no_abstract", "unresolved", "not_selected"] | None = None
    screening_states: dict[ResearchField, FieldEvidence] = Field(default_factory=dict)
    handoff: PaperHandoff | None = None

    @model_validator(mode="after")
    def check_roles(self) -> Self:
        _sorted_unique(self.roles, "roles")
        if self.handoff is not None:
            if "scored" not in self.roles:
                raise ValueError("only the scored version carries a paper handoff")
            if self.handoff.version_id != self.version_id:
                raise ValueError("the paper handoff belongs to a different version")
        if "acquired" in self.roles and self.document_id is None:
            raise ValueError("an acquired version requires its document")
        if "acquired" not in self.roles and (self.field_states or self.extractions or self.profile_status):
            raise ValueError("only an acquired version carries a strategy C profile")
        if "scored" not in self.roles and (self.screening_states or self.screening_status):
            raise ValueError("only the scored version carries abstract screening")
        return self


class StudyInput(Contract):
    study_id: Text
    versions: tuple[VersionInput, ...] = Field(min_length=1)
    ambiguous_with: tuple[str, ...] = ()
    claims: tuple[ClaimRecord, ...] = ()
    observations: tuple[ScreeningObservation, ...] = ()

    @model_validator(mode="after")
    def check_members(self) -> Self:
        version_ids = [item.version_id for item in self.versions]
        _unique(version_ids, "version")
        _unique((item.claim_id for item in self.claims), "claim")
        _sorted_unique(self.ambiguous_with, "ambiguous_with")
        roles = [role for item in self.versions for role in item.roles]
        # R12: several acquired versions are allowed (synthetic fixtures); only one can be scored.
        if roles.count("scored") > 1:
            raise ValueError("a study has at most one scored version")
        for item in (*self.claims, *self.observations):
            if item.study_id != self.study_id or item.version_id not in version_ids:
                raise ValueError("a claim or observation belongs to a different study or version")
        for item in self.versions:
            if item.handoff is not None and item.handoff.study_id != self.study_id:
                raise ValueError("the paper handoff belongs to a different study")
        return self

    def version(self, version_id: str) -> VersionInput:
        return next(item for item in self.versions if item.version_id == version_id)


class ComparisonInput(Contract):
    session_id: Text
    job_id: Text
    corpus_id: Text
    document_ids: tuple[Text, ...] = Field(min_length=1)
    index_config_key: Text
    studies: tuple[StudyInput, ...]
    input_digest: Text
    diagnostics: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_studies(self) -> Self:
        _sorted_unique(self.document_ids, "document_ids")
        _unique((item.study_id for item in self.studies), "study")
        corpus = set(self.document_ids)
        for study in self.studies:
            for version in study.versions:
                if version.document_id is not None and version.document_id not in corpus:
                    raise ValueError("a version document is outside the corpus")
            for claim in study.claims:
                if claim.document_id not in corpus:
                    raise ValueError("a claim document is outside the corpus")
        return self


class NormalizedLabel(Contract):
    label_id: Text
    raw: SourceText
    canonical: Text
    dimension: LabelDimension
    rule: NormalizationRule
    alias_entry_id: str | None = None
    anchor_claim_id: Text
    anchor_evidence_id: Text

    @model_validator(mode="after")
    def check_rule(self) -> Self:
        if (self.rule == "alias_table") != (self.alias_entry_id is not None):
            raise ValueError("an alias entry is recorded exactly when the alias table was applied")
        return self


class CellClaim(Contract):
    claim_id: Text
    version_id: Text
    polarity: Polarity
    value: SourceText
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    primary: bool
    duplicate_of: str | None = None
    # R2: a verified explicit negative that a verified on-demand result in its version disputes.
    challenged: bool = False

    @model_validator(mode="after")
    def check_claim(self) -> Self:
        _sorted_unique(self.evidence_ids, "evidence_ids")
        if self.primary and self.duplicate_of is not None:
            raise ValueError("the primary claim cannot be a duplicate")
        if self.challenged and (self.primary or self.polarity != "explicit_negative"):
            raise ValueError("only a non-primary explicit negative can be challenged")
        if self.duplicate_of == self.claim_id:
            raise ValueError("a claim cannot duplicate itself")
        return self


class MatrixCell(Contract):
    study_id: Text
    field: ResearchField
    status: CellStatus
    version_id: str | None = None
    original_values: tuple[str, ...] = ()
    normalized_labels: tuple[NormalizedLabel, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    examined_passage_ids: tuple[str, ...] = ()
    claims: tuple[CellClaim, ...] = ()
    audit_claim_ids: tuple[str, ...] = ()
    observations: tuple[ScreeningObservation, ...] = ()
    field_state: FieldEvidence | None = None
    evidence_level: EvidenceLevel | None = None
    reason: str | None = None
    challenged: bool = False
    cross_version_tension: bool = False
    version_states: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_status(self) -> Self:
        _sorted_unique(self.evidence_ids, "evidence_ids")
        _sorted_unique(self.audit_claim_ids, "audit_claim_ids")
        _unique((item.claim_id for item in self.claims), "cell claim")
        _unique((item.label_id for item in self.normalized_labels), "label")
        if any(item.field != self.field or item.study_id != self.study_id for item in self.observations):
            raise ValueError("an observation belongs to a different cell")
        if self.status == ABSTRACT_STATUS:
            if (self.claims or self.normalized_labels or self.challenged or self.cross_version_tension
                    or self.examined_passage_ids or self.reason):
                raise ValueError("an abstract cell carries only its abstract observations")
            if not self.observations or self.evidence_level != "abstract":
                raise ValueError("an abstract cell requires abstract observations")
            if any(not item.span.resolved or item.version_id != self.version_id for item in self.observations):
                raise ValueError("an abstract cell cites resolved spans of its own version")
            if list(self.evidence_ids) != sorted({item.span.evidence_id for item in self.observations}):
                raise ValueError("an abstract cell's evidence must equal its observations' spans")
            if list(self.original_values) != [item.value for item in self.observations]:
                raise ValueError("an abstract cell's values must equal its observations' values")
            return self
        if self.status in FACTUAL_STATUSES:
            primaries = [item for item in self.claims if item.primary]
            if len(primaries) != 1:
                raise ValueError("a factual cell requires exactly one primary verified claim")
            if primaries[0].polarity != self.status or primaries[0].version_id != self.version_id:
                raise ValueError("a factual cell takes its status and version from its primary claim")
            if not self.original_values:
                raise ValueError("a factual cell requires its original values")
            claimed = sorted({evidence for item in self.claims for evidence in item.evidence_ids})
            if list(self.evidence_ids) != claimed:
                raise ValueError("a factual cell's evidence must equal its claims' evidence")
            ids = {item.claim_id for item in self.claims}
            if any(item.duplicate_of is not None and item.duplicate_of not in ids for item in self.claims):
                raise ValueError("a duplicate must point to a claim in the same cell")
            # R2: a challenged negative is never primary. The challenging result leads a supported
            # cell, and the negative stays as a non-primary claim.
            if self.challenged != any(item.challenged for item in self.claims):
                raise ValueError("a cell is challenged exactly when it keeps a challenged negative")
            if self.challenged and self.status != "supported":
                raise ValueError("a challenged cell is supported and keeps its challenged negative as non-primary")
            return self
        # RC-04: unknown is never negative and never carries a fact.
        if (self.claims or self.evidence_ids or self.original_values or self.normalized_labels
                or self.challenged or self.cross_version_tension):
            raise ValueError("an unknown cell cannot carry claims, evidence, values or labels")
        if self.status == "unreported" and not self.examined_passage_ids:
            raise ValueError("an unreported cell must identify the material examined")
        if self.status != "unreported" and not self.reason:
            raise ValueError("an insufficient or unavailable cell must state its reason")
        return self


class RowVersion(Contract):
    version_id: Text
    roles: tuple[VersionRole, ...] = Field(min_length=1)


class MatrixRow(Contract):
    study_id: Text
    display_version_id: Text
    title: str | None = None
    versions: tuple[RowVersion, ...] = Field(min_length=1)
    # Engine 2's ambiguous matches, passed through unchanged: the studies stay separate rows (§5.3).
    ambiguous_with: tuple[str, ...] = ()
    availability: str | None = None
    cells: dict[ResearchField, MatrixCell]

    @model_validator(mode="after")
    def check_cells(self) -> Self:
        version_ids = {item.version_id for item in self.versions}
        _unique((item.version_id for item in self.versions), "row version")
        _sorted_unique(self.ambiguous_with, "ambiguous_with")
        if self.study_id in self.ambiguous_with:
            raise ValueError("a study cannot be ambiguous with itself")
        if self.display_version_id not in version_ids:
            raise ValueError("the display version must belong to the row")
        if set(self.cells) != set(FIELDS):
            raise ValueError("a row requires all six research fields")
        for name, cell in self.cells.items():
            if cell.field != name or cell.study_id != self.study_id:
                raise ValueError("a cell belongs to a different row or field")
            cited = {cell.version_id} - {None} | {item.version_id for item in cell.claims}
            if not cited <= version_ids:
                raise ValueError("a cell cites a version outside its row")
        return self


class ComparisonMatrix(Contract):
    rows: tuple[MatrixRow, ...] = ()

    @model_validator(mode="after")
    def check_rows(self) -> Self:
        _sorted_unique(tuple(item.study_id for item in self.rows), "matrix rows")
        return self


class GraphNode(Contract):
    node_id: Text
    kind: NodeKind
    canonical: Text
    raw_labels: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_node(self) -> Self:
        if self.node_id != f"{self.kind}:{self.canonical}":
            raise ValueError("a node identifier is its kind and canonical key")
        _sorted_unique(self.raw_labels, "raw_labels")
        return self


class GraphEdge(Contract):
    edge_id: Text
    source_id: Text
    target_id: Text
    relation: Relation
    study_id: Text
    version_id: Text
    corpus_id: Text
    claim_id: Text
    polarity: Polarity
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    tier: EdgeTier = "verified"

    @model_validator(mode="after")
    def check_edge(self) -> Self:
        _sorted_unique(self.evidence_ids, "evidence_ids")
        if self.source_id != f"study:{self.study_id}":
            raise ValueError("a factual edge starts at its study node")
        if (self.tier == "abstract") != self.claim_id.startswith("abstract:"):
            raise ValueError("abstract claim identifiers are used by abstract edges only")
        if self.tier == "abstract" and (self.polarity != "supported" or self.target_id != f"claim:{self.claim_id}"):
            raise ValueError("an abstract edge is a supported edge to its own claim node")
        return self


class ConflictPair(Contract):
    conflict_id: Text
    kind: ConflictKind
    dimension: Text
    normalized_context: tuple[Text, ...] = Field(min_length=1)
    study_a: Text
    study_b: Text
    version_a: Text
    version_b: Text
    claim_a: Text
    claim_b: Text
    evidence_a: tuple[Text, ...] = Field(min_length=1)
    evidence_b: tuple[Text, ...] = Field(min_length=1)
    reason: Text
    contradiction_asserted: Literal[False] = False
    requires_review: bool
    context_complete: bool

    @model_validator(mode="after")
    def check_pair(self) -> Self:
        if self.study_a == self.study_b:
            raise ValueError("a conflict pair requires two different studies")
        if self.claim_a == self.claim_b:
            raise ValueError("a conflict pair requires two different claims")
        for name in ("normalized_context", "evidence_a", "evidence_b"):
            _sorted_unique(getattr(self, name), name)
        if self.kind == "finding_polarity_opposition" and not self.requires_review:
            raise ValueError("opposing findings always require review")
        return self


class GapCheck(Contract):
    study_id: Text
    version_id: Text
    fields: tuple[ResearchField, ...] = Field(min_length=1)
    kind: GapClaimKind
    strength: GapStrength
    validator: Literal["paper_handoff"] | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def check_route(self) -> Self:
        # R15: a non-scored version has no validator. Engine 3 can still reject it, but it can
        # never reach verified_basis or tentative without the paper handoff.
        if self.strength == "not_handoff_validated" and self.validator is not None:
            raise ValueError("only a version without a paper handoff is not handoff validated")
        if self.strength in {"verified_basis", "tentative"} and self.validator != "paper_handoff":
            raise ValueError("a verified or tentative basis requires the paper handoff validator")
        if self.strength in {"rejected", "not_handoff_validated"} and not self.reason:
            raise ValueError("a rejected or unvalidated check must state its reason")
        return self


class SupportCount(Contract):
    dimension: CountDimension
    key: Text
    supported_studies: tuple[Text, ...] = ()
    explicit_negative_studies: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def check_studies(self) -> Self:
        _sorted_unique(self.supported_studies, "supported_studies")
        _sorted_unique(self.explicit_negative_studies, "explicit_negative_studies")
        if not (self.supported_studies or self.explicit_negative_studies):
            raise ValueError("a support count requires at least one study")
        return self


class UnknownSummary(Contract):
    unreported: int = Field(default=0, ge=0)
    insufficient_evidence: int = Field(default=0, ge=0)
    unavailable: int = Field(default=0, ge=0)
    metadata_only_studies: int = Field(default=0, ge=0)
    failed_studies: int = Field(default=0, ge=0)
    not_handoff_validated_versions: int = Field(default=0, ge=0)


class ComparisonUsage(Contract):
    model_calls: int = Field(default=0, ge=0)
    tokens: int = Field(default=0, ge=0)


class HandoffDiscrepancy(Contract):
    """R11: Engine 2 counts a `(field, value)` as verified but the gate verifies no claim with it."""

    study_id: Text
    version_id: Text
    field: ResearchField
    reasons: tuple[Text, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_reasons(self) -> Self:
        _sorted_unique(self.reasons, "reasons")
        return self


class ComparisonSnapshot(Contract):
    """An immutable comparison. `sequence` is None until the repository commits the snapshot."""

    snapshot_id: Text
    sequence: int | None = Field(default=None, ge=1)
    session_id: Text
    job_id: Text
    corpus_id: Text
    input_digest: Text
    config_digest: Text
    index_config_key: Text
    matrix: ComparisonMatrix
    labels: tuple[NormalizedLabel, ...] = ()
    nodes: tuple[GraphNode, ...] = ()
    edges: tuple[GraphEdge, ...] = ()
    support_counts: tuple[SupportCount, ...] = ()
    conflicts: tuple[ConflictPair, ...] = ()
    unknown_summary: UnknownSummary
    normalizer_identity: Text
    usage: ComparisonUsage = Field(default_factory=ComparisonUsage)
    diagnostics: tuple[str, ...] = ()
    handoff_discrepancies: tuple[HandoffDiscrepancy, ...] = ()
    # Engine 2's paper handoffs for the scored versions, kept so gap checks can be recomputed
    # from the immutable snapshot alone (RC-T06).
    handoffs: tuple[PaperHandoff, ...] = ()

    @model_validator(mode="after")
    def check_snapshot(self) -> Self:
        if self.snapshot_id != snapshot_key(self.session_id, self.job_id, self.corpus_id,
                                            self.input_digest, self.config_digest):
            raise ValueError("the snapshot identifier does not match its scope, input and configuration")
        if self.normalizer_identity == "disabled" and self.usage != ComparisonUsage():
            raise ValueError("the disabled normalizer makes no model calls")
        _sorted_unique(tuple(item.label_id for item in self.labels), "labels")
        _sorted_unique(tuple(item.node_id for item in self.nodes), "nodes")
        _sorted_unique(tuple(item.edge_id for item in self.edges), "edges")
        _sorted_unique(tuple(item.conflict_id for item in self.conflicts), "conflicts")
        _sorted_unique(tuple((item.dimension, item.key) for item in self.support_counts), "support_counts")
        _sorted_unique(tuple((item.study_id, item.version_id, item.field) for item in self.handoff_discrepancies),
                       "handoff_discrepancies")
        _sorted_unique(tuple((item.study_id, item.version_id) for item in self.handoffs), "handoffs")
        _sorted_unique(self.diagnostics, "diagnostics")
        studies = {row.study_id for row in self.matrix.rows}
        nodes = {item.node_id for item in self.nodes}
        for edge in self.edges:
            if edge.corpus_id != self.corpus_id:
                raise ValueError("an edge belongs to a different corpus")
            if edge.study_id not in studies or not {edge.source_id, edge.target_id} <= nodes:
                raise ValueError("an edge refers to a study or node outside the snapshot")
        for pair in self.conflicts:
            if not {pair.study_a, pair.study_b} <= studies:
                raise ValueError("a conflict refers to a study outside the snapshot")
        return self

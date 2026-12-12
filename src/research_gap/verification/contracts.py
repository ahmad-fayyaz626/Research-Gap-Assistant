"""Engine 5 contracts (specs/005-evidence-verification, EV-T01).

The shared `CandidateRevision` and `Decision` (research_gap/contracts.py) are used unchanged. A
`CriticDecision` wraps one `Decision` with what Engine 5 adds: the gap, the round and stage that made
it, the evidence tier (EV-E, EV-H 3), reason codes and whether it stops the gap's search (EV-H 4).

Reply models are strict JSON schemas for the model: every field is required (nullable where it may
be empty) and no extra field is allowed. They check structure only; the evidence rules are applied
per item by the critic validator (EV-T07), so one bad item never discards its valid siblings.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..contracts import CandidateRevision, Contract, Decision, Text
from ..discovery.contracts import MAX_QUERY_LENGTH, Coverage, Source
from ..gaps.contracts import EvidenceTier, VerificationCheck
from ..understanding.strategy_contracts import StrictReply

# Architecture caps (ARCHITECTURE.md, EV-01). Limits may lower these, never raise them.
MAX_ROUNDS = 2
MAX_NEW_STUDIES_PER_ROUND = 10
MAX_TOTAL_STUDIES = 45
MAX_REVISIONS_PER_CALL = 5       # at most 5 gaps, each with one latest revision
MAX_ALIASES = 8

Outcome = Literal["retain", "refine", "reject", "uncertain"]
ReplyOutcome = Literal["retain", "refine", "reject", "uncertain", "search"]
QuerySide = Literal["counter", "supporting"]
Stage = Literal["plan", "reassess", "finalize"]
Alias = Annotated[str, StringConstraints(pattern=r"^E[1-9]\d*$")]
QuoteId = Annotated[str, StringConstraints(pattern=r"^Q[1-9]\d*$")]
Retention = Literal["verified", "provisional"]
MAX_ADJUDICATED_QUOTES = 16
# EV-T13: the rule set a run is pinned to (`ev-t12` = adjudicator v2, `ev-t13` = v3 with gap form,
# consistency and the study-label rule). A record without one predates EV-T13.
Rules = Literal["ev-t12", "ev-t13"]
GapForm = Literal["stated_limitation", "missing_evaluation", "conflict", "reported_finding", "unclear"]


def _bounded(length: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=length)]


class VerificationLimits(Contract):
    """EV-C / EV-I budget values. Provisional until the live probe (EV-T11) fixes them."""

    max_rounds: int = Field(default=MAX_ROUNDS, ge=1, le=MAX_ROUNDS)
    max_new_studies_per_round: int = Field(default=MAX_NEW_STUDIES_PER_ROUND, ge=0, le=MAX_NEW_STUDIES_PER_ROUND)
    max_total_studies: int = Field(default=MAX_TOTAL_STUDIES, ge=1, le=MAX_TOTAL_STUDIES)
    max_luna_calls: int = Field(default=16, ge=0)
    max_calls_per_round: int = Field(default=8, ge=2)
    max_screen_calls: int = Field(default=2, ge=0)
    max_checks_per_round: int = Field(default=2, ge=0)
    max_full_text_per_round: int = Field(default=2, ge=0)
    max_full_text_tries_per_round: int = Field(default=4, ge=0)
    max_queries_per_round: int = Field(default=6, ge=1)
    max_provider_calls_per_round: int = Field(default=18, ge=0)
    max_seconds: float = Field(default=600, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_round_fits(self) -> Self:
        # plan (1) + screening + checks (2 calls each) + reassessment (1)
        if 1 + self.max_screen_calls + 2 * self.max_checks_per_round + 1 > self.max_calls_per_round:
            raise ValueError("the stage caps do not fit in one round's calls")
        if self.max_full_text_per_round > self.max_full_text_tries_per_round:
            raise ValueError("full texts per round cannot exceed the tries per round")
        return self


# --- model replies (strict schemas) -----------------------------------------------------------------

class QueryReply(StrictReply):
    side: QuerySide
    terms: _bounded(MAX_QUERY_LENGTH)
    facet: _bounded(160)


class CriticItemReply(StrictReply):
    """One numbered revision's answer. `search` is valid in a plan call only (checked in EV-T07)."""

    revision: int = Field(ge=1, le=MAX_REVISIONS_PER_CALL)
    outcome: ReplyOutcome
    supporting: tuple[Alias, ...] = Field(max_length=MAX_ALIASES)
    conflicting: tuple[Alias, ...] = Field(max_length=MAX_ALIASES)
    reason: _bounded(400)
    refined_claim: _bounded(400) | None
    refined_rationale: _bounded(600) | None
    refined_question: _bounded(300) | None
    queries: tuple[QueryReply, ...] = Field(max_length=2)

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        refined = (self.refined_claim, self.refined_rationale, self.refined_question)
        if (self.outcome == "refine") != all(value is not None for value in refined) or (
                self.outcome != "refine" and any(value is not None for value in refined)):
            raise ValueError("refined claim, rationale and question are given exactly for refine")
        for side in (self.supporting, self.conflicting):
            if len(set(side)) != len(side):
                raise ValueError("an alias is repeated")
        sides = [query.side for query in self.queries]
        if sides.count("counter") > 1 or sides.count("supporting") > 1:
            raise ValueError("at most one counter and one supporting query")
        return self


class AdjudicationQuoteReply(StrictReply):
    """EV-O: one quote's relevance to the gap and whether it concerns the same population, method,
    context and research question."""
    id: QuoteId
    relevance: Literal["direct", "partial", "unrelated"]
    scope: Literal["same", "different", "unclear"]


class AdjudicationItemReply(StrictReply):
    """EV-O: the adjudicator's independent assessment of one decision's evidence (it never sees the
    proposed outcome); the verdict rules turn it into upheld or not."""
    number: int = Field(ge=1, le=MAX_REVISIONS_PER_CALL)
    quotes: tuple[AdjudicationQuoteReply, ...] = Field(max_length=MAX_ADJUDICATED_QUOTES)
    gap_status: Literal["contradicted", "confirmed", "not_established"]
    strength: Literal["entails", "partial"]
    extraction_error: bool
    note_stance: Literal["contradicted", "confirmed", "not_established", "mixed"]
    reason: _bounded(400)


class AdjudicationReply(StrictReply):
    items: tuple[AdjudicationItemReply, ...] = Field(max_length=MAX_REVISIONS_PER_CALL)


class AdjudicationItemReplyV3(StrictReply):
    """EV-T13 (adjudicator v3): the EV-T12 assessment plus the gap's form and whether a quote states the
    absence. The form fields come before the note, which the instruction asks to read last."""
    number: int = Field(ge=1, le=MAX_REVISIONS_PER_CALL)
    quotes: tuple[AdjudicationQuoteReply, ...] = Field(max_length=MAX_ADJUDICATED_QUOTES)
    gap_form: GapForm
    stated_absence: bool
    gap_status: Literal["contradicted", "confirmed", "not_established"]
    strength: Literal["entails", "partial"]
    extraction_error: bool
    note_stance: Literal["contradicted", "confirmed", "not_established", "mixed"]
    reason: _bounded(400)


class AdjudicationReplyV3(StrictReply):
    items: tuple[AdjudicationItemReplyV3, ...] = Field(max_length=MAX_REVISIONS_PER_CALL)


class CriticPlanReply(StrictReply):
    items: tuple[CriticItemReply, ...] = Field(max_length=MAX_REVISIONS_PER_CALL)


class CriticReassessReply(StrictReply):
    items: tuple[CriticItemReply, ...] = Field(max_length=MAX_REVISIONS_PER_CALL)


# --- validated records -------------------------------------------------------------------------------

class CriticQuery(Contract):
    revision_id: Text
    side: QuerySide
    terms: _bounded(MAX_QUERY_LENGTH)
    facet: _bounded(160)


class CriticDecision(Contract):
    decision: Decision
    gap_id: Text
    round_number: int = Field(ge=0, le=MAX_ROUNDS)
    stage: Stage
    evidence_tier: EvidenceTier | None = None
    reason_codes: tuple[Text, ...] = ()
    stops_search: bool = False
    # EV-O: an adjudicated retain is `verified` (full-text support) or `provisional` (abstract). Neither is
    # proof that the gap exists beyond the bounded search. None for every other decision.
    retention: Retention | None = None

    @model_validator(mode="after")
    def check_tier(self) -> Self:
        uncertain = self.decision.outcome == "uncertain"
        if uncertain != (self.evidence_tier is None):
            raise ValueError("exactly an uncertain decision has no evidence tier")
        if self.retention is not None and self.decision.outcome != "retain":
            raise ValueError("only a retain has a retention")
        if self.stops_search and self.decision.outcome not in {"reject", "retain"}:
            raise ValueError("only reject or retain can stop a gap's search")
        return self


class AdjudicatedQuote(Contract):
    quote: Text                                   # Q-number in the adjudication payload
    study_id: Text
    evidence_ids: tuple[Text, ...]
    source_study: bool
    side: Literal["supporting", "conflicting"]    # recorded for the audit; never shown to the adjudicator
    relevance: Literal["direct", "partial", "unrelated"] | None = None
    scope: Literal["same", "different", "unclear"] | None = None


class Adjudication(Contract):
    """EV-O provenance: what the critic proposed, what the adjudicator found and what stood."""
    gap_id: Text
    revision_id: Text
    round_number: int = Field(ge=1, le=MAX_ROUNDS)
    stage: Literal["plan", "reassess"]
    proposed: Literal["retain", "reject"]
    upheld: bool
    reason_codes: tuple[Text, ...] = ()
    retention: Retention | None = None
    quotes: tuple[AdjudicatedQuote, ...] = ()
    gap_status: Literal["contradicted", "confirmed", "not_established"] | None = None
    strength: Literal["entails", "partial"] | None = None
    extraction_error: bool | None = None
    note_stance: Literal["contradicted", "confirmed", "not_established", "mixed"] | None = None
    reason: str | None = None
    error: str | None = None
    # EV-T13. None in records stored before EV-T13 ("not assessed"); such records are never re-evaluated.
    rules: Rules | None = None
    gap_form: GapForm | None = None
    stated_absence: bool | None = None
    evidence_key: str | None = None               # revision + quotes as shown (consistency identity)
    inconsistent_with: str | None = None          # "r<round>:<stage>" of an earlier record it contradicts


class LabelledStudy(Contract):
    study_id: Text
    version_ids: tuple[Text, ...] = ()


class LabelledEvidence(Contract):
    study_id: Text
    version_ids: tuple[Text, ...] = ()
    evidence_ids: tuple[Text, ...]


class LabelledItem(Contract):
    """One adjudicator item: its per-item study labels (`S<n>`) and quote numbers (`Q<n>`)."""
    revision_id: Text
    studies: dict[str, LabelledStudy] = Field(default_factory=dict)
    quotes: dict[str, LabelledEvidence] = Field(default_factory=dict)


class CallLabels(Contract):
    """EV-T13: the label map of one critic or adjudicator call. `document` and `operation` are the key of
    the call record (`structured_call`). Labels are local to this call (critic) or to one item (adjudicator)."""
    call: Literal["critic", "adjudicator"]
    round_number: int = Field(ge=1, le=MAX_ROUNDS)
    stage: Literal["plan", "reassess"]
    document: Text
    operation: Text
    revisions: dict[str, Text] = Field(default_factory=dict)         # item number -> revision ID
    studies: dict[str, LabelledStudy] = Field(default_factory=dict)  # critic: S<n> -> study
    evidence: dict[str, LabelledEvidence] = Field(default_factory=dict)  # critic: E<n> -> evidence
    items: dict[str, LabelledItem] = Field(default_factory=dict)     # adjudicator: item number -> labels


class RoundOutcome(Contract):
    round_number: int = Field(ge=1, le=MAX_ROUNDS)
    queries: tuple[CriticQuery, ...] = ()
    coverage: dict[Source, Coverage] = Field(default_factory=dict)
    provider_calls: int = Field(default=0, ge=0)
    hits: int = Field(default=0, ge=0)
    existing_hits: int = Field(default=0, ge=0)
    ambiguous_hits: int = Field(default=0, ge=0)
    new_studies_attempted: int = Field(default=0, ge=0, le=MAX_NEW_STUDIES_PER_ROUND)
    new_studies_analyzed: int = Field(default=0, ge=0)
    full_text_studies: tuple[Text, ...] = ()
    corpus_id_before: Text
    corpus_id_after: Text
    snapshot_id_after: Text
    checks: tuple[VerificationCheck, ...] = ()
    early_stopped_gap_ids: tuple[Text, ...] = ()
    # Studies left out of a critic request to fit the model context, per stage (T07-21; empty when it fit).
    critic_omitted: dict[Literal["plan", "reassess"], tuple[Text, ...]] = Field(default_factory=dict)
    adjudications: tuple[Adjudication, ...] = ()           # EV-O, in stage then revision order
    labels: tuple[CallLabels, ...] = ()                    # EV-T13: label maps of the round's calls
    calls: int = Field(default=0, ge=0)
    seconds: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_counts(self) -> Self:
        if self.new_studies_analyzed > self.new_studies_attempted:
            raise ValueError("more studies analysed than attempted")
        return self


class VerificationResult(Contract):
    session_id: Text
    job_id: Text
    gaps_key: Text
    starting_corpus_id: Text
    starting_snapshot_id: Text
    final_corpus_id: Text
    final_snapshot_id: Text
    revisions: tuple[CandidateRevision, ...] = ()
    decisions: tuple[CriticDecision, ...] = ()
    final: dict[Text, CriticDecision] = Field(default_factory=dict)
    rounds: tuple[RoundOutcome, ...] = Field(default=(), max_length=MAX_ROUNDS)
    status: Literal["complete", "partial", "empty", "failed"]
    stop_reason: Text
    attempted_studies: int = Field(ge=0, le=MAX_TOTAL_STUDIES)
    analyzed_studies: int = Field(ge=0)
    remaining_study_slots: int = Field(ge=0)
    model: Text
    model_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    unresolved_calls: int = Field(default=0, ge=0)
    provider_calls: int = Field(default=0, ge=0)
    elapsed_seconds: float = Field(default=0, ge=0)
    estimated_cost: float | None = None
    rules: Rules | None = None                   # EV-T13: the run's rule set (None: stored before EV-T13)

    @model_validator(mode="after")
    def check_result(self) -> Self:
        if self.remaining_study_slots != MAX_TOTAL_STUDIES - self.attempted_studies:
            raise ValueError("remaining study slots must be 45 minus the attempted studies")
        if self.analyzed_studies > self.attempted_studies:
            raise ValueError("more studies analysed than attempted")
        if self.status == "empty":
            if self.revisions or self.rounds or self.decisions or self.final:
                raise ValueError("an empty run has no revisions, rounds or decisions")
            return self
        if not self.revisions:
            raise ValueError("a non-empty run has revisions")

        known: dict[str, CandidateRevision] = {}
        latest: dict[str, str] = {}
        for revision in self.revisions:
            if revision.id in known:
                raise ValueError(f"duplicate revision: {revision.id}")
            if revision.previous_revision_id is not None:
                previous = known.get(revision.previous_revision_id)
                if previous is None or previous.gap_id != revision.gap_id:
                    raise ValueError("a revision must link to an earlier revision of the same gap")
            known[revision.id] = revision
            latest[revision.gap_id] = revision.id
        for item in self.decisions:
            revision = known.get(item.decision.revision_id)
            if revision is None or revision.gap_id != item.gap_id:
                raise ValueError("a decision names an unknown revision or another gap")

        if self.status == "failed":
            return self
        if set(self.final) != set(latest):
            raise ValueError("every gap needs exactly one final decision")
        for gap_id, item in self.final.items():
            if item not in self.decisions:
                raise ValueError("a final decision is missing from the decision history")
            if item.gap_id != gap_id or item.decision.revision_id != latest[gap_id]:
                raise ValueError("a final decision must belong to the gap's latest revision")
            if item.decision.corpus_id != self.final_corpus_id:
                raise ValueError("a final decision must be made on the final corpus")
        return self

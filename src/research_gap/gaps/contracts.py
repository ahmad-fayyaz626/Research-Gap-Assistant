"""Engine 4 decision-first contracts (decision-first DF-06, DF-07).

The reasoner's reply cites short evidence aliases (`E1`, `E2`, ...) from the brief. The validator
maps every alias back to one cited snapshot record, so a decision can only quote evidence that
Engine 3 holds for the exact study, version and field.
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..contracts import Contract, Text
from ..understanding.contracts import ResearchField
from ..understanding.strategy_contracts import StrictReply

Facet = Literal["purpose", "mechanism", "evaluation"]
FACETS: tuple[Facet, ...] = ("purpose", "mechanism", "evaluation")
EvidenceTier = Literal["verified", "abstract"]
Attribution = Literal["author_reported", "analyst_inference"]
ReplyVerdict = Literal["not_novel", "gap_candidates", "insufficient_evidence"]
FinalVerdict = Literal["not_novel", "gap_established", "gap_tentative", "insufficient_evidence"]
Support = Literal["established", "tentative", "insufficient"]
MAX_CANDIDATES = 3
MAX_VERIFICATION_CALLS = 8


# --- reasoner reply (strict JSON schema) ----------------------------------------------------------

class CheckReply(StrictReply):
    study_id: Text
    field: ResearchField
    question: Text = Field(max_length=300)


class CounterexampleReply(StrictReply):
    study_id: Text
    matched_facets: tuple[Facet, ...] = Field(min_length=1, max_length=3)
    evidence: tuple[Text, ...] = Field(min_length=1, max_length=6)
    explanation: Text = Field(max_length=400)
    check: CheckReply | None


class CandidateReply(StrictReply):
    statement: Text = Field(max_length=400)
    research_question: Text = Field(max_length=300)
    attribution: Attribution
    evidence: tuple[Text, ...] = Field(min_length=1, max_length=8)
    checks: tuple[CheckReply, ...] = Field(max_length=4)


class DecisionReply(StrictReply):
    verdict: ReplyVerdict
    counterexample: CounterexampleReply | None
    candidates: tuple[CandidateReply, ...] = Field(max_length=MAX_CANDIDATES)
    rationale: Text = Field(max_length=600)


# --- brief and resolved evidence ----------------------------------------------------------------

class EvidenceRef(Contract):
    """One citable snapshot record, shown to the reasoner as `alias`."""

    alias: Text
    study_id: Text
    version_id: Text
    field: ResearchField
    tier: EvidenceTier
    value: str
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    quotes: tuple[str, ...] = Field(min_length=1)
    location: str


class DecisionBrief(Contract):
    idea: Text
    snapshot_id: Text
    evidence: tuple[EvidenceRef, ...]
    unknown_fields: dict[str, tuple[ResearchField, ...]] = Field(default_factory=dict)
    titles: dict[str, str | None] = Field(default_factory=dict)

    def ref(self, alias: str) -> EvidenceRef | None:
        return next((item for item in self.evidence if item.alias == alias), None)


# --- validated decision and final result ---------------------------------------------------------

class VerificationCheck(Contract):
    study_id: Text
    version_id: Text
    field: ResearchField
    question: Text
    purpose: Literal["counterexample", "candidate"]
    candidate_index: int | None = None
    status: Literal["verified", "evidence_found_unverified", "unresolved", "skipped"] = "skipped"
    reason: str | None = None
    claim: str | None = None
    verdict: str | None = None
    quotes: tuple[str, ...] = ()
    pages: tuple[int | None, ...] = ()
    calls: int = 0


class Counterexample(Contract):
    study_id: Text
    title: str | None = None
    matched_facets: tuple[Facet, ...]
    explanation: str
    evidence: tuple[EvidenceRef, ...] = Field(min_length=1)
    check: VerificationCheck | None = None
    tier: EvidenceTier


class Contributor(Contract):
    study_id: Text
    version_id: Text
    field: ResearchField
    strength: str
    reason: str | None = None


class Candidate(Contract):
    statement: str
    research_question: str
    attribution: Attribution
    evidence: tuple[EvidenceRef, ...] = Field(min_length=1)
    checks: tuple[VerificationCheck, ...] = ()
    contributors: tuple[Contributor, ...] = ()
    support: Support = "tentative"
    scope_note: str


class StageUsage(Contract):
    stage: Text
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0


class DecisionResult(Contract):
    session_id: Text
    job_id: Text
    idea: Text
    verdict: FinalVerdict
    evidence_tier: EvidenceTier | None = None
    counterexample: Counterexample | None = None
    candidates: tuple[Candidate, ...] = Field(default=(), max_length=MAX_CANDIDATES)
    rationale: str = ""
    rejected: tuple[str, ...] = ()
    screened_study_ids: tuple[str, ...] = ()
    unscreened_study_ids: tuple[str, ...] = ()
    initial_snapshot_id: Text
    final_snapshot_id: Text
    corpus_id: Text
    model: Text
    stages: tuple[StageUsage, ...] = ()

    @model_validator(mode="after")
    def check_verdict(self) -> Self:
        if (self.verdict == "not_novel") != (self.counterexample is not None):
            raise ValueError("exactly a not novel verdict carries a counterexample")
        if self.verdict in {"gap_established", "gap_tentative"} and not self.candidates:
            raise ValueError("a gap verdict requires candidates")
        if self.verdict == "gap_established" and not any(item.support == "established" for item in self.candidates):
            raise ValueError("an established gap verdict requires an established candidate")
        if self.verdict == "insufficient_evidence" and (self.candidates or self.evidence_tier):
            raise ValueError("an insufficient evidence verdict carries no candidates or tier")
        if self.counterexample is not None and self.evidence_tier != self.counterexample.tier:
            raise ValueError("the verdict tier is the counterexample's tier")
        return self

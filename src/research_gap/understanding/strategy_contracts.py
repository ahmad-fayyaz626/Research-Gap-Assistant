"""Structured contracts for the three Engine 2 extraction strategies."""

from typing import Literal, Protocol

from pydantic import ConfigDict, Field, model_validator

from ..contracts import Contract, Passage, Text
from .claim_support import ClauseSupport
from .contracts import PaperProfile, ResearchField

Strategy = Literal["A", "B", "C"]
Verdict = Literal["supported", "fully_supported", "partially_supported", "contradicted", "insufficient", "unavailable"]
ACCEPTED_SUPPORT = frozenset(("supported", "fully_supported"))


class StrategySettings(Contract):
    model: Text = "chatgpt/gpt-6-luna"
    prompt: Text = "Extract only claims about the examined study, preserving explicit qualifications."
    source_tokens: int = Field(default=4000, ge=1)
    context_tokens: int = Field(default=8000, ge=2)
    output_tokens: int = Field(default=1500, ge=1)
    paper_calls: int = Field(default=12, ge=0)
    paper_tokens: int = Field(default=60000, ge=0)
    paper_input_tokens: int | None = Field(default=None, ge=0)
    paper_output_tokens: int | None = Field(default=None, ge=0)
    job_calls: int = Field(default=36, ge=0)
    job_tokens: int = Field(default=180000, ge=0)
    job_input_tokens: int | None = Field(default=None, ge=0)
    job_output_tokens: int | None = Field(default=None, ge=0)
    timeout: float = Field(default=30, gt=0, allow_inf_nan=False)
    seconds: float = Field(default=180, gt=0, allow_inf_nan=False)
    retries: int = Field(default=1, ge=0, le=2)
    followups: int = Field(default=3, ge=0, le=6)
    temperature: float = Field(default=0, ge=0, le=2)
    input_rate: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    output_rate: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cached_input_rate: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cost_limit: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    billing_mode: Literal["metered", "included_plan"] = "metered"
    requests_per_minute: int | None = Field(default=None, ge=1, le=60)
    verification_mode: Literal["individual", "batched", "field_individual"] = "individual"
    verification_calls: int = Field(default=4, ge=0)
    verification_batch_size: int = Field(default=6, ge=1, le=12)

    @model_validator(mode="after")
    def check_rates(self):
        if self.billing_mode == "included_plan" and (
            self.requests_per_minute is None or any(value is not None for value in (
                self.input_rate, self.output_rate, self.cached_input_rate, self.cost_limit,
            ))
        ):
            raise ValueError("included plan runs require rate limits and use no monetary limits")
        if self.cached_input_rate is not None and (self.input_rate is None or self.cached_input_rate > self.input_rate):
            raise ValueError("cached input rate must be at most the uncached input rate")
        return self

    def estimate(self, input_tokens: int, output_tokens: int, cached: int = 0) -> float | None:
        if self.input_rate is None or self.output_rate is None:
            return None
        cached_rate = self.cached_input_rate if self.cached_input_rate is not None else self.input_rate
        return ((input_tokens - cached) * self.input_rate + cached * cached_rate
                + output_tokens * self.output_rate) / 1_000_000


class StrictReply(Contract):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Qualifier(StrictReply):
    name: Literal["dataset", "population", "split", "metric", "unit", "comparator", "condition",
                  "method", "timepoint", "scope"]
    value: Text = Field(max_length=240)


class ProposedClaim(StrictReply):
    subject: Text = Field(max_length=160)
    attribute: Text = Field(max_length=120)
    value: Text = Field(max_length=600)
    qualifiers: tuple[Qualifier, ...] = Field(max_length=10)
    polarity: Literal["positive", "explicit_negative"]
    evidence_ids: tuple[Text, ...] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def check_qualifiers(self):
        if len({item.name for item in self.qualifiers}) != len(self.qualifiers):
            raise ValueError("duplicate qualifier")
        return self


class BatchClaims(StrictReply):
    problem: tuple[ProposedClaim, ...] = Field(max_length=12)
    methods: tuple[ProposedClaim, ...] = Field(max_length=12)
    datasets: tuple[ProposedClaim, ...] = Field(max_length=12)
    metrics: tuple[ProposedClaim, ...] = Field(max_length=12)
    findings: tuple[ProposedClaim, ...] = Field(max_length=12)
    limitations: tuple[ProposedClaim, ...] = Field(max_length=12)


class PrincipalClaim(ProposedClaim):
    comparator: Text | None
    metric: Text | None
    magnitude: Text | None


class FieldBatchClaims(BatchClaims):
    principal_result: PrincipalClaim | None


class SupportReply(StrictReply):
    verdict: Verdict
    uncovered_parts: tuple[Text, ...] = Field(default=(), max_length=12)

    @model_validator(mode="after")
    def check_coverage(self):
        if self.verdict == "partially_supported" and not self.uncovered_parts:
            raise ValueError("partial support requires uncovered parts")
        if self.verdict in ACCEPTED_SUPPORT and self.uncovered_parts:
            raise ValueError("accepted support cannot include uncovered parts")
        return self


class FullSupportReply(SupportReply):
    verdict: Literal["fully_supported", "partially_supported", "contradicted", "insufficient", "unavailable"]
    uncovered_parts: tuple[Text, ...] = Field(max_length=12)
    clauses: tuple[ClauseSupport, ...] = Field(max_length=24)


class ClaimAssessment(StrictReply):
    claim_id: Text
    verdict: Verdict
    evidence_ids: tuple[Text, ...] = Field(max_length=5)


class SupportBatchReply(StrictReply):
    assessments: tuple[ClaimAssessment, ...] = Field(min_length=1, max_length=12)


class InferenceReply(Contract):
    content: str = ""
    served_model: str | None = None
    reported_model: str | None = None
    input_tokens: int | None = Field(default=None, ge=0, strict=True)
    output_tokens: int | None = Field(default=None, ge=0, strict=True)
    cached_input_tokens: int = Field(default=0, ge=0, strict=True)
    reasoning_tokens: int = Field(default=0, ge=0, strict=True)
    error: str | None = None


class StrategyModel(Protocol):
    identity: str
    route: str

    def source_size(self, text: str) -> int: ...
    def input_size(self, payload: dict) -> int: ...
    def complete(self, payload: dict, timeout: float) -> InferenceReply: ...


class StrategySupport(Protocol):
    identity: str

    def check(self, field: ResearchField, claim: ProposedClaim, evidence: tuple[Passage, ...]) -> Verdict: ...


class ClaimObservation(Contract):
    origin: str
    verdict: Verdict
    evidence_ids: tuple[str, ...]
    resolved_ids: tuple[str, ...]


class CheckedClaim(Contract):
    id: Text
    field: ResearchField
    assertion: ProposedClaim
    verdict: Verdict
    citations: tuple[Passage, ...] = ()
    origins: tuple[str, ...]
    observations: tuple[ClaimObservation, ...]
    possible_conflicts: tuple[str, ...] = ()
    principal: PrincipalClaim | None = None
    clause_support: tuple[ClauseSupport, ...] = ()


class StrategyUsage(Contract):
    calls: int
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    reasoning_tokens: int
    charged_tokens: int
    charged_input_tokens: int
    charged_output_tokens: int
    unresolved_calls: int
    inference_seconds: float
    elapsed_seconds: float
    estimated_cost: float | None = None
    missing_token_reports: int = 0
    calls_by_phase: dict[str, int] = Field(default_factory=dict)


class StrategyProfile(Contract):
    strategy: Strategy
    profile: PaperProfile
    claims: tuple[CheckedClaim, ...]
    planned_source_slices: tuple[str, ...]
    examined_source_slices: tuple[str, ...]
    unexamined_source_slices: tuple[str, ...]
    diagnostics: tuple[str, ...]
    canonical_characters: int | None = None
    examined_characters: int | None = None
    document_read_characters: int | None = None
    unverified_claims: int | None = None

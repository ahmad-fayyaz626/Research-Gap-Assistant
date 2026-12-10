"""Inputs, provenance, and the handoff to document processing."""

from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field

from ..contracts import Contract, ResearchSession, Text

# Preserve the old source ID for reading completed results already stored in SQLite.
Source = Literal["openalex", "core", "arxiv", "semantic_scholar"]
SOURCES: tuple[Source, ...] = ("openalex", "core", "arxiv")


class Limits(Contract):
    calls: int = Field(default=24, ge=3, le=100)
    seconds: float = Field(default=90, gt=0, le=600)
    retries: int = Field(default=1, ge=0, le=3)
    pages: int = Field(default=2, ge=1, le=5)
    page_size: int = Field(default=25, ge=1, le=100)
    model_calls: int = Field(default=4, ge=0, le=10)
    model_tokens: int = Field(default=12288, ge=0, le=50000)


class DiscoveryRequest(Contract):
    session: ResearchSession
    job_id: Text
    target: int = Field(default=25, ge=20, le=30)
    limits: Limits = Field(default_factory=Limits)
    evaluation: bool = False

    @property
    def language(self) -> str | None:
        return self.session.language.lower() if self.session.language else ("en" if self.evaluation else None)


MAX_QUERY_LENGTH = 240


class Query(Contract):
    terms: Text = Field(max_length=MAX_QUERY_LENGTH)
    facet: Text = Field(max_length=160)


class Proposal(Contract):
    objective: Text = Field(max_length=500)
    concepts: tuple[Text, ...] = Field(default=(), max_length=8)
    queries: tuple[Query, ...] = Field(default=(), max_length=3)
    clarification: Text | None = Field(default=None, max_length=300)


class Plan(Proposal):
    served_model: str | None = None
    reason: str
    parent: int | None = None
    fallback: bool = False


class Record(Contract):
    source: Source
    work_id: Text
    title: str | None = None
    abstract: str | None = None
    authors: tuple[str, ...] = ()
    doi: str | None = None
    arxiv_id: str | None = None
    published: str | None = None
    language: str | None = None
    venue: str | None = None
    kind: str | None = None
    peer_reviewed: bool | None = None
    locations: tuple[str, ...] = ()
    open_pdf_locations: tuple[str, ...] = ()

    @property
    def version_id(self) -> str:
        return f"{self.source}:{self.work_id}"


class Page(Contract):
    records: tuple[Record, ...] = ()
    next_cursor: str | None = None
    skipped: int = 0


class SearchAttempt(Contract):
    source: Source
    query: Query
    cursor: str | None = None
    filters: dict[str, str] = Field(default_factory=dict)
    retrieved_at: datetime
    status: Literal["success", "error", "limit", "unattempted"]
    page: Page | None = None
    reason: str | None = None
    retryable: bool = False
    retry_after: float = 0
    attempt: int = 0


class RankedStudy(Contract):
    id: Text
    versions: tuple[Record, ...]
    scored_version_id: Text
    rank: int
    score: float
    fields: tuple[str, ...]


class Coverage(Contract):
    status: Literal["complete", "partial", "failed", "unattempted"]
    pages: int
    hits: int
    reasons: tuple[str, ...] = ()


class DiscoveryResult(Contract):
    session_id: Text
    job_id: Text
    idea: Text
    date_from: str | None = None
    date_to: str | None = None
    language: str | None = None
    plans: tuple[Plan, ...] = ()
    searches: tuple[SearchAttempt, ...] = ()
    coverage: dict[Source, Coverage]
    status: Literal["complete", "partial", "failed", "clarification"]
    question: str | None = None
    selected: tuple[RankedStudy, ...] = ()
    pooled_records: int = 0
    resolved_studies: int = 0
    excluded: dict[str, str] = Field(default_factory=dict)
    ambiguous_matches: tuple[tuple[str, str], ...] = ()
    shortfall: int
    stop_reason: str
    ranker: str
    model: str
    provider_calls: int
    model_calls: int
    model_tokens: int
    unresolved_calls: int
    elapsed_seconds: float
    estimated_model_cost: float | None = None


class Provider(Protocol):
    source: Source
    min_interval: float

    def filters(self, request: DiscoveryRequest) -> dict[str, str]: ...

    def fetch(
        self, request: DiscoveryRequest, query: Query, cursor: str | None, timeout: float
    ) -> Page: ...

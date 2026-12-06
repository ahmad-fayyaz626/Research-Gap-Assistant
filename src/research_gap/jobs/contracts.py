from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator

from ..contracts import Contract, Language, Text
from ..discovery.contracts import DiscoveryResult


class SubmitResearch(Contract):
    idea: Text
    date_from: date | None = None
    date_to: date | None = None
    language: Language | None = None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must be on or before date_to")
        return self


class JobIds(Contract):
    session_id: str
    job_id: str


class ClarificationAnswer(Contract):
    answer: Text = Field(max_length=500)


class FixtureResult(Contract):
    fixture_id: Text
    study_ids: tuple[Text, ...]

    @model_validator(mode="after")
    def unique_studies(self) -> Self:
        if len(set(self.study_ids)) != len(self.study_ids):
            raise ValueError("fixture result must contain unique studies")
        return self


class JobView(JobIds):
    status: Literal["queued", "running", "completed", "failed", "awaiting_clarification"]
    stage: str
    completed_steps: int
    total_steps: int = 2
    coverage: Literal["fixture_only", "pending", "complete", "partial", "failed", "clarification"] = "fixture_only"
    selected_studies: int = 0
    provider_calls: int = 0
    committed_search_pages: int = 0
    result: FixtureResult | None = None
    error: str | None = None
    discovery: DiscoveryResult | None = None

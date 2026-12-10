"""Data shapes shared across research stages."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SourceText = Annotated[str, StringConstraints(min_length=1)]
Language = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z]{2,3}$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResearchSession(Contract):
    id: Text
    idea: Text
    date_from: date | None = None
    date_to: date | None = None
    language: Language | None = None

    @model_validator(mode="after")
    def check_dates(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must be on or before date_to")
        return self


class Study(Contract):
    id: Text
    title: Text


class ProviderReference(Contract):
    provider: Literal["openalex", "core", "arxiv", "semantic_scholar"]
    work_id: Text


class PaperVersion(Contract):
    id: Text
    study_id: Text
    kind: Literal["preprint", "published", "unknown"]
    peer_reviewed: bool | None = None
    providers: tuple[ProviderReference, ...] = Field(min_length=1)


class SourceDocument(Contract):
    id: Text
    session_id: Text
    version_id: Text
    availability: Literal["full_text", "abstract_only", "metadata_only"]
    parsing: Literal["parsed", "partial", "failed", "not_attempted"]
    pages: tuple[SourceText, ...] = ()
    abstract: SourceText | None = None
    representation_id: Text | None = None

    @model_validator(mode="after")
    def check_content(self) -> Self:
        if self.pages and (self.availability != "full_text" or self.parsing != "parsed"):
            raise ValueError("page text requires successfully parsed full text")
        if self.parsing == "parsed" and not (self.pages or self.representation_id):
            raise ValueError("successful PDF parsing requires page text")
        if self.parsing == "partial" and not self.representation_id:
            raise ValueError("partial parsing requires a coverage representation")
        if (self.availability == "abstract_only" and not self.abstract) or (
            self.availability == "metadata_only" and self.abstract
        ):
            raise ValueError("abstract does not match source availability")
        return self


class Passage(Contract):
    id: Text
    study_id: Text
    document_id: Text
    page: int | None = Field(default=None, ge=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: SourceText
    representation_id: Text | None = None
    region_id: Text | None = None

    @model_validator(mode="after")
    def verify_region_reference(self) -> Self:
        if bool(self.representation_id) != bool(self.region_id):
            raise ValueError("representation and region references must be supplied together")
        return self


class CorpusSnapshot(Contract):
    id: Text
    document_ids: tuple[Text, ...] = Field(min_length=1)


class Extraction(Contract):
    study_id: Text
    field: Text
    status: Literal["supported", "explicit_negative", "unreported", "insufficient_evidence"]
    value: Text | None = None
    examined_passage_ids: tuple[Text, ...] = ()
    evidence_ids: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def check_status(self) -> Self:
        if self.status in {"supported", "explicit_negative"}:
            if not self.value or not self.evidence_ids:
                raise ValueError("a factual extraction requires a value and evidence")
        elif self.value is not None or self.evidence_ids:
            raise ValueError("unknown extractions cannot assert a value or evidence")
        if self.status == "unreported" and not self.examined_passage_ids:
            raise ValueError("unreported fields must identify material examined")
        if not set(self.evidence_ids).issubset(self.examined_passage_ids):
            raise ValueError("extraction evidence must be in the examined passages")
        return self


class CandidateRevision(Contract):
    id: Text
    gap_id: Text
    previous_revision_id: Text | None = None
    corpus_id: Text
    claim: Text
    rationale: Text
    question: Text
    evidence_ids: tuple[Text, ...] = Field(min_length=1)


class Decision(Contract):
    revision_id: Text
    corpus_id: Text
    outcome: Literal["retain", "refine", "reject", "uncertain"]
    supporting_ids: tuple[Text, ...] = ()
    conflicting_ids: tuple[Text, ...] = ()
    reason: Text

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        if set(self.supporting_ids).intersection(self.conflicting_ids):
            raise ValueError("a passage cannot be listed on both sides of one decision")
        if self.outcome == "retain" and not self.supporting_ids:
            raise ValueError("retain requires supporting evidence")
        if self.outcome == "reject" and not self.conflicting_ids:
            raise ValueError("reject requires conflicting evidence")
        return self

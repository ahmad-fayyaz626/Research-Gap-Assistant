"""Stored acquisition results and bounds for the document-processing stage."""

from pathlib import Path

from pydantic import Field, model_validator

from ..contracts import Contract, CorpusSnapshot, PaperVersion, SourceDocument
from ..document import DocumentRepresentation
from .parser import TextBlock


class AcquisitionConfig(Contract):
    storage_root: Path
    max_bytes: int = Field(default=25_000_000, ge=5, le=25_000_000)
    timeout_seconds: float = Field(default=20, gt=0, le=20)
    max_redirects: int = Field(default=3, ge=0, le=3)
    retry_deadlines: bool = True
    retries: int = Field(default=1, ge=0, le=1)
    per_host_interval: float = Field(default=1, ge=0)
    max_pages: int = Field(default=300, ge=1)
    max_characters: int = Field(default=2_000_000, ge=1)
    processing_seconds: float = Field(default=45, gt=0, allow_inf_nan=False)
    parser_batch_pages: int = Field(default=8, ge=1, le=32)
    fallback_pages: int = Field(default=8, ge=0, le=50)


class AcquisitionOutcome(Contract):
    session_id: str
    job_id: str
    study_id: str
    scored_version_id: str
    acquired_version_id: str
    paper_version: PaperVersion
    document: SourceDocument
    blocks: tuple[TextBlock, ...] = ()
    sha256: str | None = None
    source_url: str | None = None
    failure_reason: str | None = None
    failed_page: int | None = Field(default=None, ge=1)
    representation: DocumentRepresentation | None = None

    @model_validator(mode="after")
    def verify_representation(self):
        representation = self.representation
        if self.document.representation_id != (representation.id if representation else None):
            raise ValueError("document and representation identities differ")
        if representation and representation.pdf_sha256 != self.sha256:
            raise ValueError("PDF digest differs from the representation source")
        return self


class AcquisitionBatchResult(Contract):
    session_id: str
    job_id: str
    corpus: CorpusSnapshot | None
    outcomes: tuple[AcquisitionOutcome, ...]
    attempted_studies: int
    full_text_parsed: int
    full_text_failed_with_abstract: int
    abstract_only: int
    metadata_only: int
    failed_fetches: int
    cap_reached: bool
    time_limit_reached: bool = False
    full_text_partial: int = 0

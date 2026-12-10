"""Boundary between local passage indexing and paper analysis."""

from typing import Literal, Protocol, Self

from pydantic import Field, model_validator

from ..acquisition.repository import stable_key
from ..contracts import Contract, Passage, Text


class ChunkConfig(Contract):
    max_tokens: int = Field(default=400, ge=1)
    overlap_tokens: int = Field(default=50, ge=0)
    embedding_identity: Text

    @model_validator(mode="after")
    def check_overlap(self) -> Self:
        if self.overlap_tokens >= self.max_tokens:
            raise ValueError("overlap must be smaller than the passage token limit")
        return self

    @property
    def key(self) -> str:
        return stable_key("page-token-chunks-v2", self.model_dump_json())


class IndexStatus(Contract):
    session_id: Text
    job_id: Text
    study_id: Text
    document_id: Text
    version_id: Text
    config_key: Text
    status: Literal["indexed", "failed", "skipped_no_text"]
    passage_count: int = 0
    reason: str | None = None


class PaperScope(Contract):
    study_id: Text
    version_id: Text
    document_id: Text


class RetrievalQuery(Contract):
    session_id: Text
    job_id: Text
    paper: PaperScope | None = None
    corpus_id: Text | None = None
    query: Text = Field(max_length=1200)
    top_k: int = Field(default=5, ge=1, le=10)
    exclude_passage_ids: tuple[Text, ...] = Field(default=(), max_length=20)

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        if self.paper is None and self.corpus_id is None:
            raise ValueError("retrieval requires a paper or a corpus snapshot")
        return self


class RetrievedPassage(Contract):
    passage: Passage
    version_id: Text
    score: float
    rank: int


class RetrievalOutcome(Contract):
    status: Literal["ok", "no_index", "error"]
    hits: tuple[RetrievedPassage, ...] = ()
    reason: str | None = None


class PassageTokenizer(Protocol):
    @property
    def max_input_tokens(self) -> int: ...

    @property
    def special_tokens(self) -> int: ...

    def token_offsets(self, text: str) -> list[tuple[int, int]]: ...


class Embedder(PassageTokenizer, Protocol):
    identity: str

    def encode_passages(self, texts: list[str], *, max_content_tokens: int | None = None): ...


class PassageRetriever(Protocol):
    def retrieve(self, query: RetrievalQuery) -> RetrievalOutcome: ...

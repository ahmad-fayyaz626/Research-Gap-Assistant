"""Load and cross-check one frozen research example."""

from pathlib import Path
from typing import Iterable, Protocol, Self, TypeVar

from pydantic import model_validator

from .contracts import (
    CandidateRevision,
    Contract,
    CorpusSnapshot,
    Decision,
    Extraction,
    PaperVersion,
    Passage,
    ResearchSession,
    SourceDocument,
    Study,
    Text,
)


class Identified(Protocol):
    @property
    def id(self) -> str: ...


Record = TypeVar("Record", bound=Identified)


def index(records: Iterable[Record]) -> dict[str, Record]:
    by_id: dict[str, Record] = {}
    for record in records:
        if record.id in by_id:
            raise ValueError(f"duplicate identifier: {record.id}")
        by_id[record.id] = record
    return by_id


def require_keys(ids: Iterable[str], available: Iterable[str], label: str) -> None:
    missing = set(ids).difference(available)
    if missing:
        raise ValueError(f"{label}: {', '.join(sorted(missing))}")


class FrozenExample(Contract):
    id: Text
    session: ResearchSession
    studies: tuple[Study, ...]
    versions: tuple[PaperVersion, ...]
    documents: tuple[SourceDocument, ...]
    passages: tuple[Passage, ...]
    corpora: tuple[CorpusSnapshot, ...]
    starting_corpus_id: Text
    discoverable_corpus_id: Text
    extractions: tuple[Extraction, ...]
    revisions: tuple[CandidateRevision, ...]
    decisions: tuple[Decision, ...]

    @model_validator(mode="after")
    def check_links(self) -> Self:
        studies, versions = index(self.studies), index(self.versions)
        documents, passages = index(self.documents), index(self.passages)
        corpora = index(self.corpora)
        require_keys((v.study_id for v in self.versions), studies, "unknown study")
        require_keys((d.version_id for d in self.documents), versions, "unknown version")
        if any(d.session_id != self.session.id for d in self.documents):
            raise ValueError("document belongs to a different session")

        for passage in self.passages:
            require_keys((passage.document_id,), documents, "unknown passage document")
            document = documents[passage.document_id]
            if versions[document.version_id].study_id != passage.study_id:
                raise ValueError("passage study does not own the cited version")
            source = document.abstract
            if passage.page is not None:
                source = (
                    document.pages[passage.page - 1]
                    if passage.page <= len(document.pages)
                    else None
                )
            if source is None or not (
                passage.start < passage.end <= len(source)
                and source[passage.start : passage.end] == passage.quote
            ):
                raise ValueError(f"invalid passage location or quote: {passage.id}")

        for corpus in self.corpora:
            require_keys(corpus.document_ids, documents, "unknown corpus document")
            if len(set(corpus.document_ids)) != len(corpus.document_ids):
                raise ValueError("duplicate corpus document")
        require_keys(
            (self.starting_corpus_id, self.discoverable_corpus_id),
            corpora,
            "unknown fixture corpus",
        )
        if not set(corpora[self.starting_corpus_id].document_ids) < set(
            corpora[self.discoverable_corpus_id].document_ids
        ):
            raise ValueError("discoverable pool must contain and extend the starting corpus")

        for extraction in self.extractions:
            require_keys((extraction.study_id,), studies, "unknown extraction study")
            for passage_id in extraction.examined_passage_ids:
                require_keys((passage_id,), passages, "unknown examined passage")
                if passages[passage_id].study_id != extraction.study_id:
                    raise ValueError("extraction examined a different study")

        self._check_decisions(corpora, passages)
        return self

    def _check_decisions(
        self, corpora: dict[str, CorpusSnapshot], passages: dict[str, Passage]
    ) -> None:
        def check_scope(corpus_id: str, evidence_ids: Iterable[str]) -> None:
            require_keys((corpus_id,), corpora, "unknown evidence corpus")
            ids = tuple(evidence_ids)
            require_keys(ids, passages, "unknown evidence passage")
            require_keys(
                (passages[passage_id].document_id for passage_id in ids),
                corpora[corpus_id].document_ids,
                "evidence outside the examined corpus",
            )

        index(self.revisions)
        earlier: dict[str, CandidateRevision] = {}
        for revision in self.revisions:
            if revision.previous_revision_id is not None:
                previous = earlier.get(revision.previous_revision_id)
                if previous is None or previous.gap_id != revision.gap_id:
                    raise ValueError("a revision must link to an earlier revision of the same gap")
            check_scope(revision.corpus_id, revision.evidence_ids)
            earlier[revision.id] = revision

        for decision in self.decisions:
            require_keys((decision.revision_id,), earlier, "unknown candidate revision")
            check_scope(decision.corpus_id, (*decision.supporting_ids, *decision.conflicting_ids))
            require_keys(
                corpora[earlier[decision.revision_id].corpus_id].document_ids,
                corpora[decision.corpus_id].document_ids,
                "decision corpus omits candidate source material",
            )

    def study_count(self, corpus_id: str) -> int:
        corpus = index(self.corpora)[corpus_id]
        documents, versions = index(self.documents), index(self.versions)
        return len({versions[documents[doc_id].version_id].study_id for doc_id in corpus.document_ids})


def load_example(path: Path) -> FrozenExample:
    return FrozenExample.model_validate_json(path.read_text(encoding="utf-8"))

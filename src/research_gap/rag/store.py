"""Commit SQLite passage records only after the local vector write succeeds."""

import json
from pathlib import Path

from ..acquisition.contracts import AcquisitionOutcome
from ..acquisition.repository import AcquisitionRepository, stable_key
from ..contracts import Passage
from .chunker import chunk_document
from .contracts import ChunkConfig, Embedder, IndexStatus


SCHEMA = """
CREATE TABLE IF NOT EXISTS document_indexes (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    config_key TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, document_id, config_key),
    FOREIGN KEY (session_id, job_id, document_id) REFERENCES source_documents(session_id, job_id, document_id)
);
CREATE TABLE IF NOT EXISTS passages (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    config_key TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    passage_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, document_id, config_key, ordinal),
    UNIQUE (session_id, job_id, config_key, passage_id),
    FOREIGN KEY (session_id, job_id, document_id, config_key) REFERENCES document_indexes
);
"""


class PassageIndex:
    def __init__(self, repository: AcquisitionRepository, config: ChunkConfig, embedder: Embedder, collection):
        if config.embedding_identity != embedder.identity:
            raise ValueError("embedding model does not match index configuration")
        self.repository = repository
        self.config = config
        self.embedder = embedder
        self.collection = collection
        with self.repository.jobs.connect() as db:
            db.executescript(SCHEMA)

    @classmethod
    def persistent(cls, repository: AcquisitionRepository, config: ChunkConfig, embedder: Embedder,
                   path: Path):
        import chromadb

        client = chromadb.PersistentClient(path=str(path), settings=chromadb.Settings(anonymized_telemetry=False))
        collection = client.get_or_create_collection(
            f"passages-{config.key[:48]}", embedding_function=None,
            metadata={"hnsw:space": "cosine"},
        )
        return cls(repository, config, embedder, collection)

    def index(self, outcome: AcquisitionOutcome) -> IndexStatus:
        if ((outcome.session_id, outcome.job_id) != self.repository.scope
                or self.repository.get(outcome.study_id) != outcome):
            raise ValueError("indexing requires a committed document in this run")
        previous = self.status(outcome.document.id)
        if previous and previous.status != "failed":
            return previous
        state, reason = "skipped_no_text", None
        try:
            passages = chunk_document(outcome.document, outcome.study_id, self.config, self.embedder,
                                      outcome.representation)
            if passages:
                self._upsert(outcome.acquired_version_id, passages)
                state = "indexed"
        except Exception as error:
            # Never surface library exception details containing source text or paths.
            state, reason = "failed", type(error).__name__
            passages = ()
        status = IndexStatus(
            session_id=outcome.session_id, job_id=outcome.job_id, study_id=outcome.study_id,
            version_id=outcome.acquired_version_id, document_id=outcome.document.id, config_key=self.config.key,
            status=state, reason=reason, passage_count=len(passages),
        )
        args = (*self.repository.scope, status.document_id, self.config.key)
        with self.repository.jobs.write() as db:
            db.execute("""INSERT INTO document_indexes VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, job_id, document_id, config_key)
                DO UPDATE SET status=excluded.status, payload=excluded.payload""",
                       (*args, status.status, status.model_dump_json()))
            db.executemany("INSERT OR IGNORE INTO passages VALUES (?, ?, ?, ?, ?, ?, ?)",
                           ((*args, number, passage.id, passage.model_dump_json())
                            for number, passage in enumerate(passages)))
        return status

    def status(self, document_id: str) -> IndexStatus | None:
        with self.repository.jobs.connect() as db:
            row = db.execute("""SELECT payload FROM document_indexes
                WHERE session_id=? AND job_id=? AND document_id=? AND config_key=?""",
                             (*self.repository.scope, document_id, self.config.key)).fetchone()
        return IndexStatus.model_validate_json(row[0]) if row else None

    def _upsert(self, version_id: str, passages: tuple[Passage, ...]) -> None:
        session_id, job_id = self.repository.scope
        # Small batches bound model memory and stay below Chroma's transaction limit.
        for offset in range(0, len(passages), 64):
            batch = passages[offset:offset + 64]
            vectors = self.embedder.encode_passages(
                [passage.quote for passage in batch], max_content_tokens=self.config.max_tokens,
            )
            self.collection.upsert(
                ids=[stable_key(job_id, passage.id) for passage in batch], embeddings=vectors,
                metadatas=[{"session_id": session_id, "job_id": job_id, "version_id": version_id,
                            "study_id": passage.study_id, "document_id": passage.document_id,
                            "passage_id": passage.id} for passage in batch],
            )

    def passages(self, document_id: str) -> tuple[Passage, ...]:
        with self.repository.jobs.connect() as db:
            rows = db.execute("""SELECT payload FROM passages WHERE session_id=? AND job_id=?
                AND document_id=? AND config_key=? ORDER BY ordinal""",
                              (*self.repository.scope, document_id, self.config.key)).fetchall()
        return tuple(Passage.model_validate_json(row[0]) for row in rows)

    def passage(self, document_id: str, passage_id: str) -> Passage | None:
        with self.repository.jobs.connect() as db:
            row = db.execute("""SELECT payload FROM passages WHERE session_id=? AND job_id=?
                AND document_id=? AND config_key=? AND passage_id=?""",
                             (*self.repository.scope, document_id, self.config.key, passage_id)).fetchone()
        return Passage.model_validate_json(row[0]) if row else None

    def ready(self, corpus_id: str | None = None) -> tuple[IndexStatus, ...]:
        with self.repository.jobs.connect() as db:
            document_ids = None
            if corpus_id is not None:
                row = db.execute("""SELECT document_ids FROM corpus_snapshots
                    WHERE session_id=? AND job_id=? AND corpus_id=?""", (*self.repository.scope, corpus_id)).fetchone()
                if row is None:
                    return ()
                document_ids = set(json.loads(row[0]))
            rows = db.execute("""SELECT document_id, payload FROM document_indexes
                WHERE session_id=? AND job_id=? AND config_key=? AND status='indexed' ORDER BY document_id""",
                              (*self.repository.scope, self.config.key)).fetchall()
        return tuple(IndexStatus.model_validate_json(row["payload"]) for row in rows
                     if document_ids is None or row["document_id"] in document_ids)

    def rebuild_index(self) -> None:
        for status in self.ready():
            self._upsert(status.version_id, self.passages(status.document_id))

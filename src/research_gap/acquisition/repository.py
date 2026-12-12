"""Durable acquisition slots, download attempts, and committed documents."""

from hashlib import sha256
import json
from time import time

from ..contracts import CorpusSnapshot
from ..jobs.contracts import JobIds
from ..jobs.repository import JobRepository
from .contracts import AcquisitionOutcome


SCHEMA = """
CREATE TABLE IF NOT EXISTS study_attempts (
    session_id TEXT NOT NULL REFERENCES sessions(id),
    job_id TEXT NOT NULL REFERENCES jobs(id),
    study_id TEXT NOT NULL,
    target TEXT NOT NULL,
    started_at REAL NOT NULL,
    PRIMARY KEY (session_id, job_id, study_id)
);
CREATE TABLE IF NOT EXISTS acquisition_attempts (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    study_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    location_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'unresolved', 'failed', 'downloaded')),
    reason TEXT,
    retryable INTEGER NOT NULL DEFAULT 0,
    digest TEXT,
    source_url TEXT,
    retry_at REAL,
    FOREIGN KEY (session_id, job_id, study_id) REFERENCES study_attempts
);
CREATE TABLE IF NOT EXISTS source_documents (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    study_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, study_id),
    UNIQUE (session_id, job_id, document_id),
    FOREIGN KEY (session_id, job_id, study_id) REFERENCES study_attempts
);
CREATE TABLE IF NOT EXISTS corpus_snapshots (
    session_id TEXT NOT NULL REFERENCES sessions(id),
    job_id TEXT NOT NULL REFERENCES jobs(id),
    corpus_id TEXT NOT NULL,
    document_ids TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, corpus_id)
);
CREATE TABLE IF NOT EXISTS parser_attempts (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    study_id TEXT NOT NULL,
    unit_key TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    status TEXT NOT NULL,
    reserved_seconds REAL NOT NULL,
    elapsed_seconds REAL,
    result TEXT,
    PRIMARY KEY (session_id, job_id, study_id, unit_key, attempt),
    FOREIGN KEY (session_id, job_id, study_id) REFERENCES study_attempts
);
CREATE TABLE IF NOT EXISTS document_representations (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    representation_id TEXT NOT NULL,
    manifest TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, representation_id),
    FOREIGN KEY (session_id, job_id, document_id) REFERENCES source_documents(session_id, job_id, document_id)
);
"""


def stable_key(*parts: str) -> str:
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


class AcquisitionRepository:
    def __init__(self, jobs: JobRepository, ids: JobIds):
        self.jobs = jobs
        self.ids = ids
        jobs.session(ids)
        with jobs.connect() as db:
            db.executescript(SCHEMA)

    @property
    def scope(self) -> tuple[str, str]:
        return self.ids.session_id, self.ids.job_id

    def admit(self, study_id: str, target_key: str, limit: int) -> bool:
        with self.jobs.write() as db:
            row = db.execute("""SELECT target FROM study_attempts
                              WHERE session_id=? AND job_id=? AND study_id=?""",
                             (*self.scope, study_id)).fetchone()
            if row:
                if row["target"] != target_key:
                    raise ValueError("a reserved study cannot change version candidates on replay")
                return True
            if self._attempted(db) >= min(limit, 45):
                return False
            db.execute("INSERT INTO study_attempts VALUES (?, ?, ?, ?, ?)",
                       (*self.scope, study_id, target_key, time()))
            return True

    def _attempted(self, db) -> int:
        return db.execute("SELECT count(*) FROM study_attempts WHERE session_id=? AND job_id=?",
                          self.scope).fetchone()[0]

    def attempts(self, study_id: str, version_id: str, location_key: str):
        with self.jobs.write() as db:
            args = (*self.scope, study_id, version_id, location_key)
            match = "session_id=? AND job_id=? AND study_id=? AND version_id=? AND location_key=?"
            db.execute(f"UPDATE acquisition_attempts SET status='unresolved' WHERE {match} AND status='pending'",
                       args)
            return db.execute(f"SELECT * FROM acquisition_attempts WHERE {match} ORDER BY id", args).fetchall()

    def reserve(self, study_id: str, version_id: str, location_key: str) -> int:
        with self.jobs.write() as db:
            return db.execute("""INSERT INTO acquisition_attempts
                (session_id, job_id, study_id, version_id, location_key, status)
                VALUES (?, ?, ?, ?, ?, 'pending')""", (*self.scope, study_id, version_id, location_key)).lastrowid

    def settle(self, attempt_id: int, status: str, *, reason=None, retryable=False,
               digest=None, source_url=None, retry_at=None) -> None:
        with self.jobs.write() as db:
            db.execute("""UPDATE acquisition_attempts
                SET status=?, reason=?, retryable=?, digest=?, source_url=?, retry_at=?
                WHERE session_id=? AND job_id=? AND id=? AND status IN ('pending','unresolved')""",
                       (status, reason, int(retryable), digest, source_url, retry_at, *self.scope, attempt_id))

    def get(self, study_id: str) -> AcquisitionOutcome | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT outcome FROM source_documents
                               WHERE session_id=? AND job_id=? AND study_id=?""",
                             (*self.scope, study_id)).fetchone()
        return AcquisitionOutcome.model_validate_json(row["outcome"]) if row else None

    def commit(self, outcome: AcquisitionOutcome) -> None:
        if (outcome.session_id, outcome.job_id) != self.scope:
            raise ValueError("document scope does not match the run")
        with self.jobs.write() as db:
            db.execute("INSERT INTO source_documents VALUES (?, ?, ?, ?, ?)",
                       (*self.scope, outcome.study_id, outcome.document.id, outcome.model_dump_json()))
            if outcome.representation:
                representation = outcome.representation
                db.execute("INSERT INTO document_representations VALUES (?, ?, ?, ?, ?, ?)",
                           (*self.scope, outcome.document.id, representation.source_id, representation.id,
                            representation.model_dump_json()))
            self._snapshot(db)

    def parser_checkpoint(self, study_id, key):
        with self.jobs.write() as db:
            args = (*self.scope, study_id, key)
            db.execute("""UPDATE parser_attempts SET status='unresolved' WHERE session_id=? AND job_id=?
                          AND study_id=? AND unit_key=? AND status='pending'""", args)
            return db.execute("""SELECT * FROM parser_attempts WHERE session_id=? AND job_id=?
                          AND study_id=? AND unit_key=? ORDER BY attempt DESC LIMIT 1""", args).fetchone()

    def reserve_parser(self, study_id, key, attempt, seconds):
        with self.jobs.write() as db:
            db.execute("INSERT INTO parser_attempts VALUES (?, ?, ?, ?, ?, 'pending', ?, NULL, NULL)",
                       (*self.scope, study_id, key, attempt, seconds))

    def settle_parser(self, study_id, key, attempt, seconds, result):
        with self.jobs.write() as db:
            db.execute("""UPDATE parser_attempts SET status='settled', elapsed_seconds=?, result=?
                          WHERE session_id=? AND job_id=? AND study_id=? AND unit_key=? AND attempt=?
                          AND status='pending'""", (seconds, json.dumps(result, ensure_ascii=False),
                                                     *self.scope, study_id, key, attempt))

    def _snapshot(self, db, exclude_studies=()) -> CorpusSnapshot | None:
        excluded = set(exclude_studies)
        document_ids = tuple(row[0] for row in db.execute("""SELECT document_id, study_id FROM source_documents
                             WHERE session_id=? AND job_id=? ORDER BY document_id""", self.scope)
                             if row[1] not in excluded)
        if not document_ids:
            return None
        snapshot = CorpusSnapshot(id=stable_key(*self.scope, *document_ids), document_ids=document_ids)
        db.execute("INSERT OR IGNORE INTO corpus_snapshots VALUES (?, ?, ?, ?)",
                   (*self.scope, snapshot.id, json.dumps(document_ids)))
        return snapshot

    def summary(self, exclude_studies=()) -> tuple[CorpusSnapshot | None, int, int]:
        """The corpus of the committed documents (without those of `exclude_studies`), and the counts of
        attempted studies and failed fetches over the whole job."""
        with self.jobs.write() as db:
            snapshot = self._snapshot(db, exclude_studies)
            failed = db.execute("""SELECT count(*) FROM acquisition_attempts
                                WHERE session_id=? AND job_id=? AND status='failed'""", self.scope).fetchone()[0]
            return snapshot, self._attempted(db), failed

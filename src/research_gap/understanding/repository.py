"""SQLite checkpoints and shared extraction-call accounting."""

import json
from time import time

from ..acquisition.repository import AcquisitionRepository
from .contracts import AnalysisLimits, AnalysisUsage, CheckedField, ModelReply, PaperProfile, load_saved_paper_profile


SCHEMA = """
CREATE TABLE IF NOT EXISTS understanding_runs (
    session_id TEXT NOT NULL REFERENCES sessions(id),
    job_id TEXT NOT NULL REFERENCES jobs(id),
    configuration TEXT NOT NULL,
    started REAL NOT NULL,
    PRIMARY KEY (session_id, job_id)
);
CREATE TABLE IF NOT EXISTS understanding_attempts (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    field TEXT NOT NULL,
    expansion INTEGER NOT NULL,
    reserved_tokens INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','unresolved','settled','failed')),
    reply TEXT,
    elapsed_seconds REAL,
    FOREIGN KEY (session_id, job_id) REFERENCES understanding_runs
);
CREATE TABLE IF NOT EXISTS understanding_fields (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    field TEXT NOT NULL,
    outcome TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, document_id, field),
    FOREIGN KEY (session_id, job_id) REFERENCES understanding_runs
);
CREATE TABLE IF NOT EXISTS understanding_retrieval (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    field TEXT NOT NULL,
    ranked_ids TEXT NOT NULL,
    diagnostics TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, document_id, field),
    FOREIGN KEY (session_id, job_id) REFERENCES understanding_runs
);
CREATE TABLE IF NOT EXISTS paper_profiles (
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    PRIMARY KEY (session_id, job_id, document_id),
    FOREIGN KEY (session_id, job_id) REFERENCES understanding_runs
);
"""


class AnalysisRepository:
    def __init__(self, acquisition: AcquisitionRepository, configuration: str):
        self.jobs = acquisition.jobs
        self.scope = acquisition.scope
        self.configuration = configuration
        with self.jobs.connect() as db:
            db.executescript(SCHEMA)

    def saved_configuration(self) -> str | None:
        with self.jobs.connect() as db:
            row = db.execute("SELECT configuration FROM understanding_runs WHERE session_id=? AND job_id=?",
                             self.scope).fetchone()
        return row[0] if row else None

    def retrieval(self, document_id: str, field: str):
        with self.jobs.connect() as db:
            row = db.execute("""SELECT ranked_ids, diagnostics FROM understanding_retrieval
                WHERE session_id=? AND job_id=? AND document_id=? AND field=?""",
                             (*self.scope, document_id, field)).fetchone()
        return (tuple(json.loads(row[0])), tuple(json.loads(row[1]))) if row else None

    def save_retrieval(self, document_id: str, field: str, ranked_ids: tuple[str, ...],
                       diagnostics: tuple[str, ...]) -> None:
        with self.jobs.write() as db:
            db.execute("INSERT INTO understanding_retrieval VALUES (?, ?, ?, ?, ?, ?)",
                       (*self.scope, document_id, field, json.dumps(ranked_ids), json.dumps(diagnostics)))

    def start(self) -> float:
        with self.jobs.write() as db:
            db.execute("INSERT OR IGNORE INTO understanding_runs VALUES (?, ?, ?, ?)",
                       (*self.scope, self.configuration, time()))
            started, configuration = db.execute("""SELECT started, configuration FROM understanding_runs
                WHERE session_id=? AND job_id=?""", self.scope).fetchone()
            if configuration != self.configuration:
                raise ValueError("resume with the same model, index configuration, and analysis limits")
            db.execute("""UPDATE understanding_attempts SET status='unresolved'
                WHERE session_id=? AND job_id=? AND status='pending'""", self.scope)
        return started

    def _usage(self, db) -> AnalysisUsage:
        row = db.execute("""SELECT count(*), coalesce(sum(json_extract(reply, '$.tokens')),0),
                coalesce(sum(coalesce(json_extract(reply, '$.tokens'), reserved_tokens)),0),
                count(CASE WHEN status IN ('pending', 'unresolved') THEN 1 END),
                sum(json_extract(reply, '$.estimated_cost')), coalesce(sum(elapsed_seconds),0)
            FROM understanding_attempts WHERE session_id=? AND job_id=?""", self.scope).fetchone()
        return AnalysisUsage(calls=row[0], tokens_reported=row[1], tokens_charged=row[2], unresolved_calls=row[3],
                             estimated_cost=row[4], seconds=row[5])

    def usage(self) -> AnalysisUsage:
        with self.jobs.connect() as db:
            return self._usage(db)

    def saved_reply(self, document_id: str, field: str, expansion: bool):
        with self.jobs.connect() as db:
            return db.execute("""SELECT status, reply FROM understanding_attempts WHERE
                session_id=? AND job_id=? AND document_id=? AND field=? AND expansion=?
                AND status IN ('settled','failed') ORDER BY id DESC LIMIT 1""",
                              (*self.scope, document_id, field, int(expansion))).fetchone()

    def reserve(self, document_id: str, field: str, expansion: bool, limits: AnalysisLimits) -> int | None:
        with self.jobs.write() as db:
            usage = self._usage(db)
            if (usage.calls >= limits.model_calls
                    or usage.tokens_charged + limits.tokens_per_call > limits.token_budget):
                return None
            key = (*self.scope, document_id, field, int(expansion))
            count = db.execute("""SELECT count(*) FROM understanding_attempts WHERE
                session_id=? AND job_id=? AND document_id=? AND field=? AND expansion=?""", key).fetchone()[0]
            if count >= 2:
                return None
            return db.execute("""INSERT INTO understanding_attempts
                (session_id, job_id, document_id, field, expansion, reserved_tokens, status)
                VALUES (?, ?, ?, ?, ?, ?, 'pending')""", (*key, limits.tokens_per_call)).lastrowid

    def settle(self, attempt: int, reply: ModelReply | None, elapsed: float) -> None:
        with self.jobs.write() as db:
            db.execute("""UPDATE understanding_attempts SET status=?, reply=?, elapsed_seconds=?
                WHERE session_id=? AND job_id=? AND id=? AND status='pending'""",
                       ("settled" if reply else "failed", reply.model_dump_json() if reply else None,
                        elapsed, *self.scope, attempt))

    def field(self, document_id: str, field: str) -> CheckedField | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT outcome FROM understanding_fields
                WHERE session_id=? AND job_id=? AND document_id=? AND field=?""",
                             (*self.scope, document_id, field)).fetchone()
        return CheckedField.model_validate_json(row[0]) if row else None

    def save_field(self, document_id: str, outcome: CheckedField) -> None:
        with self.jobs.write() as db:
            db.execute("INSERT INTO understanding_fields VALUES (?, ?, ?, ?, ?)",
                       (*self.scope, document_id, outcome.extraction.field, outcome.model_dump_json()))

    def profile(self, document_id: str) -> PaperProfile | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT profile FROM paper_profiles
                WHERE session_id=? AND job_id=? AND document_id=?""", (*self.scope, document_id)).fetchone()
        return load_saved_paper_profile(json.loads(row[0])) if row else None

    def save_profile(self, profile: PaperProfile) -> None:
        with self.jobs.write() as db:
            db.execute("INSERT INTO paper_profiles VALUES (?, ?, ?, ?)",
                       (*self.scope, profile.document_id, profile.model_dump_json()))

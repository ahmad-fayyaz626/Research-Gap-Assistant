"""Write-ahead attempt journal and published discovery results in the job database. """
# Saves search attempts, completed pages, and the final shortlist so the worker can resume after interruption.

from time import time
from typing import TYPE_CHECKING

from ..jobs.contracts import JobIds
from .contracts import DiscoveryRequest, DiscoveryResult

if TYPE_CHECKING:
    from ..jobs.repository import JobRepository


SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_runs (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    request TEXT NOT NULL,
    started REAL NOT NULL,
    stage TEXT NOT NULL DEFAULT 'planning',
    paused_at REAL,
    question TEXT,
    answer TEXT,
    result TEXT
);
CREATE TABLE IF NOT EXISTS discovery_attempts (
    job_id TEXT NOT NULL REFERENCES discovery_runs(job_id),
    operation TEXT NOT NULL,
    number INTEGER NOT NULL,
    kind TEXT NOT NULL,
    source TEXT,
    reserved_tokens INTEGER NOT NULL,
    started REAL NOT NULL,
    payload TEXT,
    actual_tokens INTEGER,
    PRIMARY KEY(job_id, operation, number)
);
"""


class Journal:
    def __init__(self, jobs: "JobRepository", ids: JobIds, request: DiscoveryRequest, clock=time):
        self.jobs, self.ids, self.clock = jobs, ids, clock
        if (request.session.id, request.job_id) != (ids.session_id, ids.job_id):
            raise ValueError("discovery request does not belong to this job")
        with jobs.write() as db:
            row = db.execute(
                "SELECT status, checkpoint FROM jobs WHERE id = ? AND session_id = ?",
                (ids.job_id, ids.session_id),
            ).fetchone()
            if row is None or row["status"] != "running" or row["checkpoint"]:
                raise ValueError("discovery requires a running discovery job")
            db.execute(
                "INSERT OR IGNORE INTO discovery_runs(job_id, request, started) VALUES (?, ?, ?)",
                (ids.job_id, request.model_dump_json(), clock()),
            )
            run = db.execute("SELECT * FROM discovery_runs WHERE job_id = ?", (ids.job_id,)).fetchone()
        self.request = DiscoveryRequest.model_validate_json(run["request"])
        self.started = run["started"]
        self.answer = run["answer"]
        self.paused = run["paused_at"] is not None

    def stage(self, value: str) -> None:
        with self.jobs.write() as db:
            db.execute("UPDATE discovery_runs SET stage = ? WHERE job_id = ?", (value, self.ids.job_id))

    def attempts(self, key: str):
        with self.jobs.connect() as db:
            return db.execute(
                "SELECT * FROM discovery_attempts WHERE job_id = ? AND operation = ? ORDER BY number",
                (self.ids.job_id, key),
            ).fetchall()

    def usage(self, db=None) -> dict:
        if db is None:
            with self.jobs.connect() as connection:
                return self.usage(connection)
        provider, model, actual, charged, unresolved = db.execute("""
            SELECT count(CASE WHEN kind = 'provider' THEN 1 END),
                   count(CASE WHEN kind = 'model' THEN 1 END),
                   coalesce(sum(actual_tokens), 0),
                   coalesce(sum(coalesce(actual_tokens, reserved_tokens)), 0),
                   count(CASE WHEN payload IS NULL THEN 1 END)
            FROM discovery_attempts WHERE job_id = ?
            """, (self.ids.job_id,)).fetchone()
        return dict(provider_calls=provider, model_calls=model, model_tokens=actual,
                    charged_tokens=charged, unresolved_calls=unresolved)

    def remaining(self) -> float:
        return max(0, self.request.limits.seconds - self.elapsed())

    def elapsed(self) -> float:
        return max(0, self.clock() - self.started)

    def available_at(self, source: str, spacing: float) -> float:
        with self.jobs.connect() as db:
            last = db.execute(
                "SELECT max(started) FROM discovery_attempts WHERE source = ?", (source,),
            ).fetchone()[0]
        return (last + spacing) if last is not None else 0.0

    def reserve(self, key: str, number: int, kind: str, source=None, tokens=0) -> bool:
        limits = self.request.limits
        with self.jobs.write() as db:
            usage = self.usage(db)
            if self.remaining() <= 0:
                return False
            if kind == "provider" and usage["provider_calls"] >= limits.calls:
                return False
            if kind == "model" and (
                usage["model_calls"] >= limits.model_calls
                or usage["charged_tokens"] + tokens > limits.model_tokens
            ):
                return False
            db.execute(
                """INSERT INTO discovery_attempts
                   (job_id, operation, number, kind, source, reserved_tokens, started)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (self.ids.job_id, key, number, kind, source, tokens, self.clock()),
            )
        return True

    def settle(self, key: str, number: int, payload: str, tokens: int | None = None):
        with self.jobs.write() as db:
            changed = db.execute(
                """UPDATE discovery_attempts SET payload = ?, actual_tokens = ?
                   WHERE job_id = ? AND operation = ? AND number = ? AND payload IS NULL""",
                (payload, tokens, self.ids.job_id, key, number),
            ).rowcount
            if changed != 1:
                raise ValueError("attempt already settled or unreserved")

    def publish(self, result: DiscoveryResult) -> None:
        if (result.session_id, result.job_id) != (self.ids.session_id, self.ids.job_id):
            raise ValueError("discovery result does not belong to this job")
        with self.jobs.write() as db:
            if result.status == "clarification":
                db.execute(
                    """UPDATE discovery_runs SET result = ?, question = ?, paused_at = ?, stage = 'clarification'
                       WHERE job_id = ?""",
                    (result.model_dump_json(), result.question, self.clock(), self.ids.job_id),
                )
            else:
                db.execute(
                    "UPDATE discovery_runs SET result = ?, stage = 'finished' WHERE job_id = ?",
                    (result.model_dump_json(), self.ids.job_id),
                )
                db.execute(
                    "UPDATE jobs SET status = ? WHERE id = ? AND session_id = ?",
                    ("failed" if result.status == "failed" else "completed", self.ids.job_id, self.ids.session_id),
                )

# this function is called when the user answers a question
def answer_question(jobs: "JobRepository", ids: JobIds, answer: str, clock=time) -> bool:
    with jobs.write() as db:
        return db.execute(
            """UPDATE discovery_runs SET answer = ?, started = started + max(0, ? - paused_at),
                      paused_at = NULL, question = NULL, result = NULL, stage = 'planning'
               WHERE paused_at IS NOT NULL AND job_id =
                   (SELECT id FROM jobs WHERE id = ? AND session_id = ? AND status = 'running')""",
            (answer, clock(), ids.job_id, ids.session_id),
        ).rowcount == 1

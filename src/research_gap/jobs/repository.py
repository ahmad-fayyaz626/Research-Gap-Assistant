"""SQLite boundaries for submission, progress, and committed stage outputs."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from ..contracts import ResearchSession
from ..discovery.contracts import DiscoveryResult
from ..discovery.repository import SCHEMA
from .contracts import FixtureResult, JobIds, JobView, SubmitResearch

STAGES = {0: "load_fixture", 1: "publish_fixture", 2: "finished"}
FINAL_STEP = max(STAGES)


class JobRepository:
    def __init__(self, path: Path):
        self.path = path.resolve()

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    @contextmanager
    def write(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, request TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    sequence INTEGER PRIMARY KEY,
                    id TEXT UNIQUE NOT NULL,
                    session_id TEXT NOT NULL REFERENCES sessions(id),
                    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed')),
                    checkpoint INTEGER NOT NULL DEFAULT 0 CHECK(checkpoint BETWEEN 0 AND 2),
                    error TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_running_job ON jobs(status)
                    WHERE status = 'running';
                CREATE TABLE IF NOT EXISTS checkpoints (
                    job_id TEXT NOT NULL REFERENCES jobs(id),
                    step INTEGER NOT NULL CHECK(step BETWEEN 1 AND 2),
                    output TEXT NOT NULL,
                    PRIMARY KEY(job_id, step)
                );
                """)
            db.executescript(SCHEMA)

    def submit(self, request: SubmitResearch) -> JobIds:
        session = ResearchSession(id=uuid4().hex, **request.model_dump())
        ids = JobIds(session_id=session.id, job_id=uuid4().hex)
        with self.write() as db:
            db.execute("INSERT INTO sessions VALUES (?, ?)", (session.id, session.model_dump_json()))
            db.execute(
                "INSERT INTO jobs(id, session_id, status) VALUES (?, ?, 'queued')",
                (ids.job_id, ids.session_id),
            )
        return ids

    def _view(self, db: sqlite3.Connection, ids: JobIds) -> JobView | None:
        row = db.execute(
            """SELECT j.*, c.output, d.stage AS discovery_stage, d.result AS discovery_result
               FROM jobs j LEFT JOIN checkpoints c
                   ON c.job_id = j.id AND c.step = j.checkpoint
               LEFT JOIN discovery_runs d ON d.job_id = j.id
               WHERE j.session_id = ? AND j.id = ?""",
            (ids.session_id, ids.job_id),
        ).fetchone()
        if row is None:
            return None
        if row["discovery_stage"]:
            result = DiscoveryResult.model_validate_json(row["discovery_result"]) if row["discovery_result"] else None
            final = row["status"] in {"completed", "failed"}
            attempts, pages = db.execute("""
                SELECT count(*), count(CASE WHEN json_extract(payload, '$.status') = 'success' THEN 1 END)
                FROM discovery_attempts WHERE job_id = ? AND kind = 'provider'
                """, (ids.job_id,)).fetchone()
            return JobView(
                **ids.model_dump(), status="awaiting_clarification" if row["discovery_stage"] == "clarification"
                else row["status"], stage=row["discovery_stage"], completed_steps=int(final), total_steps=1,
                coverage=result.status if result else "pending", selected_studies=len(result.selected) if result else 0,
                provider_calls=attempts, committed_search_pages=pages,
                discovery=result, error=result.stop_reason if result and result.status == "failed" else None,
            )
        output = FixtureResult.model_validate_json(row["output"]) if row["output"] else None
        return JobView(
            **ids.model_dump(),
            status=row["status"],
            stage=STAGES[row["checkpoint"]],
            completed_steps=row["checkpoint"],
            total_steps=FINAL_STEP,
            selected_studies=len(output.study_ids) if output else 0,
            result=output if row["status"] == "completed" else None,
            error=row["error"],
        )

    def view(self, ids: JobIds) -> JobView | None:
        with self.connect() as db:
            return self._view(db, ids)

    def session(self, ids: JobIds) -> ResearchSession:
        with self.connect() as db:
            row = db.execute(
                """SELECT s.request FROM sessions s JOIN jobs j ON s.id = j.session_id
                   WHERE s.id = ? AND j.id = ?""",
                (ids.session_id, ids.job_id),
            ).fetchone()
        if row is None:
            raise ValueError("unknown session and job")
        return ResearchSession.model_validate_json(row["request"])

    def claim(self) -> JobView | None:
        with self.write() as db:
            row = db.execute(
                """SELECT id, session_id FROM jobs WHERE status IN ('running', 'queued')
                   ORDER BY (status = 'running') DESC, sequence LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            ids = JobIds(job_id=row["id"], session_id=row["session_id"])
            db.execute("UPDATE jobs SET status = 'running' WHERE id = ?", (ids.job_id,))
            return self._view(db, ids)

    def output(self, ids: JobIds, step: int) -> FixtureResult | None:
        with self.connect() as db:
            row = db.execute(
                """SELECT c.output FROM checkpoints c JOIN jobs j ON j.id = c.job_id
                   WHERE j.session_id = ? AND j.id = ? AND c.step = ?""",
                (ids.session_id, ids.job_id, step),
            ).fetchone()
        return FixtureResult.model_validate_json(row["output"]) if row else None

    def commit(self, ids: JobIds, step: int, output: FixtureResult) -> None:
        if step not in range(1, FINAL_STEP + 1):
            raise ValueError("unknown checkpoint")
        with self.write() as db:
            job = self._view(db, ids)
            if job is None:
                raise ValueError("job not found")
            if step <= job.completed_steps:
                existing = db.execute(
                    "SELECT output FROM checkpoints WHERE job_id = ? AND step = ?",
                    (ids.job_id, step),
                ).fetchone()
                if existing and FixtureResult.model_validate_json(existing["output"]) == output:
                    return
                raise ValueError("checkpoint output conflicts with the committed result")
            if job.status != "running" or step != job.completed_steps + 1:
                raise ValueError("only the next step of a running job can be committed")
            db.execute(
                "INSERT INTO checkpoints VALUES (?, ?, ?)",
                (ids.job_id, step, output.model_dump_json()),
            )
            db.execute(
                "UPDATE jobs SET checkpoint = ?, status = ? WHERE id = ?",
                (step, "completed" if step == FINAL_STEP else "running", ids.job_id),
            )

    def fail(self, ids: JobIds, message: str) -> None:
        with self.write() as db:
            db.execute(
                """UPDATE jobs SET status = 'failed', error = ?
                   WHERE session_id = ? AND id = ? AND status = 'running'""",
                (message, ids.session_id, ids.job_id),
            )

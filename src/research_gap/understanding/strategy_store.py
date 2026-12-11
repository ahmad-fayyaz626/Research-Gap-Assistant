"""Store strategy-scoped requests, usage reservations, and final profiles."""

import json
from collections import Counter
from time import time
from typing import Literal

from ..acquisition.repository import AcquisitionRepository
from ..contracts import Passage
from .contracts import load_saved_paper_profile
from .strategy_contracts import InferenceReply, Strategy, StrategyProfile, StrategySettings, StrategyUsage

SCHEMA = """
CREATE TABLE IF NOT EXISTS engine2_strategy_runs (
    session_id TEXT NOT NULL, job_id TEXT NOT NULL, strategy TEXT NOT NULL,
    configuration TEXT NOT NULL, started REAL NOT NULL, finished REAL,
    PRIMARY KEY(session_id, job_id, strategy)
);
CREATE TABLE IF NOT EXISTS engine2_strategy_calls (
    id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, job_id TEXT NOT NULL, strategy TEXT NOT NULL,
    document_id TEXT NOT NULL, operation_id TEXT NOT NULL, evidence_ids TEXT NOT NULL,
    input_reserved INTEGER NOT NULL, output_reserved INTEGER NOT NULL, cost_reserved REAL,
    status TEXT NOT NULL, reply TEXT, elapsed REAL,
    FOREIGN KEY(session_id, job_id, strategy) REFERENCES engine2_strategy_runs
);
CREATE INDEX IF NOT EXISTS engine2_strategy_call_scope
    ON engine2_strategy_calls(session_id, job_id, strategy, document_id, operation_id);
CREATE TABLE IF NOT EXISTS engine2_strategy_profiles (
    session_id TEXT NOT NULL, job_id TEXT NOT NULL, strategy TEXT NOT NULL, document_id TEXT NOT NULL,
    corpus_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(session_id, job_id, strategy, document_id),
    FOREIGN KEY(session_id, job_id, strategy) REFERENCES engine2_strategy_runs
);
CREATE TABLE IF NOT EXISTS engine2_strategy_plans (
    session_id TEXT NOT NULL, job_id TEXT NOT NULL, strategy TEXT NOT NULL, document_id TEXT NOT NULL,
    operation TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(session_id, job_id, strategy, document_id, operation),
    FOREIGN KEY(session_id, job_id, strategy) REFERENCES engine2_strategy_runs
);
CREATE TABLE IF NOT EXISTS engine2_strategy_slices (
    session_id TEXT NOT NULL, job_id TEXT NOT NULL, strategy TEXT NOT NULL, document_id TEXT NOT NULL,
    slice_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(session_id, job_id, strategy, document_id, slice_id),
    FOREIGN KEY(session_id, job_id, strategy) REFERENCES engine2_strategy_runs
);
"""


class StrategyStore:
    def __init__(self, repository: AcquisitionRepository, strategy: Strategy | Literal["screening", "screening_v2", "screening_v3", "on_demand", "decision"],
                 configuration: str, settings: StrategySettings):
        self.jobs = repository.jobs
        self.scope = (*repository.scope, strategy)
        self.settings = settings
        with self.jobs.connect() as db:
            db.executescript(SCHEMA)
        with self.jobs.write() as db:
            db.execute("INSERT OR IGNORE INTO engine2_strategy_runs VALUES (?, ?, ?, ?, ?, NULL)",
                       (*self.scope, configuration, time()))
            self.started, saved = db.execute("""SELECT started, configuration FROM engine2_strategy_runs
                WHERE session_id=? AND job_id=? AND strategy=?""", self.scope).fetchone()
            if saved != configuration:
                raise ValueError("resume with the same strategy configuration")
            db.execute("""UPDATE engine2_strategy_calls SET status='unresolved'
                WHERE session_id=? AND job_id=? AND strategy=? AND status='pending'""", self.scope)

    def plan(self, document: str, operation: str, default=None):
        key = (*self.scope, document, operation)
        with self.jobs.write() as db:
            if default is not None:
                db.execute("INSERT OR IGNORE INTO engine2_strategy_plans VALUES (?, ?, ?, ?, ?, ?)",
                           (*key, json.dumps(default)))
            row = db.execute("""SELECT payload FROM engine2_strategy_plans WHERE
                session_id=? AND job_id=? AND strategy=? AND document_id=? AND operation=?""", key).fetchone()
        return json.loads(row[0]) if row else None

    def profile(self, document: str, corpus: str) -> StrategyProfile | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT corpus_id, payload FROM engine2_strategy_profiles WHERE
                session_id=? AND job_id=? AND strategy=? AND document_id=?""", (*self.scope, document)).fetchone()
        if row is not None and row[0] != corpus:
            raise ValueError("resume with the original corpus snapshot")
        return self.decode_profile(row[1]) if row else None

    @staticmethod
    def decode_profile(payload: str) -> StrategyProfile:
        data = json.loads(payload)
        data["profile"] = load_saved_paper_profile(data["profile"]).model_dump(mode="json")
        return StrategyProfile.model_validate_json(json.dumps(data))

    def save_profile(self, result: StrategyProfile) -> None:
        profile = result.profile
        with self.jobs.write() as db:
            db.execute("INSERT INTO engine2_strategy_profiles VALUES (?, ?, ?, ?, ?, ?)",
                       (*self.scope, profile.document_id, profile.corpus_id, result.model_dump_json()))

    def save_slices(self, document: str, parts: tuple[Passage, ...]) -> None:
        with self.jobs.write() as db:
            db.executemany("INSERT OR IGNORE INTO engine2_strategy_slices VALUES (?, ?, ?, ?, ?, ?)",
                           ((*self.scope, document, item.id, item.model_dump_json()) for item in parts))

    def slice(self, document: str, identifier: str) -> Passage | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT payload FROM engine2_strategy_slices WHERE session_id=? AND job_id=?
                AND strategy=? AND document_id=? AND slice_id=?""", (*self.scope, document, identifier)).fetchone()
        return Passage.model_validate_json(row[0]) if row else None

    def finish(self) -> None:
        with self.jobs.write() as db:
            db.execute("""UPDATE engine2_strategy_runs SET finished=COALESCE(finished, ?)
                WHERE session_id=? AND job_id=? AND strategy=?""", (time(), *self.scope))

    def _calls(self, db, document: str | None = None):
        criteria = "session_id=? AND job_id=? AND strategy=?"
        values = self.scope
        if document is not None:
            criteria += " AND document_id=?"
            values = (*values, document)
        return db.execute(f"SELECT * FROM engine2_strategy_calls WHERE {criteria} ORDER BY id", values).fetchall()

    def _usage(self, rows) -> StrategyUsage:
        reported_in = reported_out = reported_cached = reasoning = charged_in = charged_out = unresolved = 0
        costs = []
        phases = Counter()
        missing = 0
        for row in rows:
            prefix, separator, _ = row["operation_id"].partition(":")
            phases[prefix if separator else "individual_legacy"] += 1
            reply = InferenceReply.model_validate_json(row["reply"]) if row["reply"] else None
            if (row["status"] in {"pending", "unresolved"} or
                    (reply is not None and reply.error in {"inference_unavailable", "served_model_mismatch",
                                                           "usage_unavailable"})):
                unresolved += 1
            if reply is not None:
                reported_in += reply.input_tokens or 0
                reported_out += reply.output_tokens or 0
                reported_cached += reply.cached_input_tokens
                reasoning += reply.reasoning_tokens
            if reply is not None and reply.input_tokens is not None and reply.output_tokens is not None:
                charged_in += reply.input_tokens
                charged_out += reply.output_tokens
                costs.append(self.settings.estimate(reply.input_tokens, reply.output_tokens,
                                                    min(reply.cached_input_tokens, reply.input_tokens)))
            else:
                missing += 1
                charged_in += row["input_reserved"]
                charged_out += row["output_reserved"]
                costs.append(row["cost_reserved"])
        return StrategyUsage(calls=len(rows), input_tokens=reported_in, output_tokens=reported_out,
                             cached_input_tokens=reported_cached, reasoning_tokens=reasoning,
                             charged_tokens=charged_in + charged_out,
                             charged_input_tokens=charged_in, charged_output_tokens=charged_out,
                             unresolved_calls=unresolved, inference_seconds=sum(row["elapsed"] or 0 for row in rows),
                             elapsed_seconds=max(0, time() - self.started),
                             estimated_cost=None if any(cost is None for cost in costs) else sum(costs),
                             missing_token_reports=missing, calls_by_phase=dict(phases))

    def usage(self, document: str | None = None) -> StrategyUsage:
        with self.jobs.connect() as db:
            result = self._usage(self._calls(db, document))
            finished = db.execute("""SELECT finished FROM engine2_strategy_runs WHERE session_id=? AND job_id=?
                AND strategy=?""", self.scope).fetchone()[0]
        return result if finished is None else result.model_copy(update={"elapsed_seconds": max(0, finished - self.started)})

    def checkpoint(self, document: str, operation: str) -> InferenceReply | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT reply FROM engine2_strategy_calls WHERE session_id=? AND job_id=? AND
                strategy=? AND document_id=? AND operation_id=? AND status='settled' ORDER BY id DESC LIMIT 1""",
                             (*self.scope, document, operation)).fetchone()
        return InferenceReply.model_validate_json(row[0]) if row else None

    def reserve(self, document: str, operation: str, evidence: tuple[str, ...], inputs: int,
                paper_call_cap: int, phase_cap: int | None = None,
                verification_headroom: tuple[int, int] = (0, 0)) -> int | None:
        settings = self.settings
        outputs = settings.output_tokens
        charged = inputs + outputs
        reserve_input, reserve_output = verification_headroom
        cost = settings.estimate(inputs, outputs)
        with self.jobs.write() as db:
            job = self._calls(db)
            paper = [row for row in job if row["document_id"] == document]
            used_job, used_paper = self._usage(job), self._usage(paper)
            token_limits = (
                (used_job.charged_input_tokens + inputs + reserve_input, settings.job_input_tokens),
                (used_job.charged_output_tokens + outputs + reserve_output, settings.job_output_tokens),
                (used_paper.charged_input_tokens + inputs + reserve_input, settings.paper_input_tokens),
                (used_paper.charged_output_tokens + outputs + reserve_output, settings.paper_output_tokens),
            )
            halted = db.execute("""SELECT 1 FROM engine2_strategy_calls WHERE session_id=? AND job_id=?
                AND json_extract(reply, '$.error') IN
                ('served_model_mismatch','usage_unavailable','usage_limit_exceeded','route_not_qualified',
                'provider_quota_or_rate_limit') LIMIT 1""",
                                self.scope[:2]).fetchone()
            if (time() >= self.started + settings.seconds
                    or halted is not None
                    or used_job.calls >= settings.job_calls or used_paper.calls >= paper_call_cap
                    or (phase_cap is not None and
                        sum(row["operation_id"].startswith(operation.partition(":")[0] + ":") for row in paper)
                        >= phase_cap)
                    or used_job.charged_tokens + charged + reserve_input + reserve_output > settings.job_tokens
                    or used_paper.charged_tokens + charged + reserve_input + reserve_output > settings.paper_tokens
                    or any(limit is not None and total > limit for total, limit in token_limits)
                    or sum(row["operation_id"] == operation for row in paper) >= 1 + settings.retries
                    or (settings.cost_limit is not None and
                        (cost is None or used_job.estimated_cost is None
                         or used_job.estimated_cost + cost > settings.cost_limit))):
                return None
            return db.execute("""INSERT INTO engine2_strategy_calls
                (session_id, job_id, strategy, document_id, operation_id, evidence_ids, input_reserved,
                 output_reserved, cost_reserved, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')""",
                              (*self.scope, document, operation, json.dumps(evidence), inputs, outputs, cost)).lastrowid

    def settle(self, attempt: int, reply: InferenceReply, elapsed: float, *, retryable: bool) -> None:
        with self.jobs.write() as db:
            db.execute("""UPDATE engine2_strategy_calls SET status=?, reply=?, elapsed=?
                WHERE session_id=? AND job_id=? AND strategy=? AND id=? AND status='pending'""",
                       ("failed" if retryable else "settled", reply.model_dump_json(), elapsed, *self.scope, attempt))

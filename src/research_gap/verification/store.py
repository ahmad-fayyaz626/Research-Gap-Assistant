"""Engine 5 input loader and ledger (EV-T03).

`load_fast_path` reads the finished fast-path results with plain SELECTs: no model, no credentials, no
network, and no strategy run row is written. `VerificationLedger` stores Engine 5's own entries in the
shared `engine2_strategy_plans` table under strategy `verification`, counts Engine 5's model calls over its
three strategies, and keeps a persisted elapsed-time total so that a resumed run respects the time budget.
"""

import json
from dataclasses import dataclass
from time import time
from typing import Callable

from ..acquisition.repository import AcquisitionRepository, stable_key
from ..discovery.contracts import DiscoveryRequest
from ..gaps.contracts import DecisionResult, GapDiscoveryResult
from ..gaps.decide import RESULT_KEY as DECISION_KEY
from ..gaps.literature import STRATEGY as GAPS_STRATEGY
from ..jobs.worker import worker_slot
from ..understanding.strategy_contracts import InferenceReply, StrategySettings
from ..understanding.strategy_store import SCHEMA, StrategyStore

REVISION = "verification-v1"
STRATEGY = "verification"
SCREENING_STRATEGY = "verification_screening"
ON_DEMAND_STRATEGY = "verification_on_demand"
STRATEGIES = (STRATEGY, SCREENING_STRATEGY, ON_DEMAND_STRATEGY)
DOCUMENT = "@verification"
ELAPSED = "elapsed:"
UNRESOLVED_ERRORS = {"inference_unavailable", "served_model_mismatch", "usage_unavailable"}


@dataclass(frozen=True)
class FastPathInput:
    decision: DecisionResult
    gaps: GapDiscoveryResult
    gaps_key: str
    idea: str
    request: DiscoveryRequest | None
    settings_fingerprint: str


@dataclass(frozen=True)
class LedgerUsage:
    calls: int
    input_tokens: int
    output_tokens: int
    unresolved_calls: int
    estimated_cost: float | None


def _plans(db, scope, strategy: str, document: str, prefix: str):
    return db.execute("""SELECT operation, payload FROM engine2_strategy_plans WHERE session_id=? AND job_id=?
        AND strategy=? AND document_id=? AND substr(operation, 1, ?)=? ORDER BY operation""",
                      (*scope, strategy, document, len(prefix), prefix)).fetchall()


def load_fast_path(repo: AcquisitionRepository) -> FastPathInput:
    """The stored fast-path decision and candidate gaps of this (session, job)."""
    scope = repo.scope
    with repo.jobs.connect() as db:
        db.executescript(SCHEMA)
        gaps_rows = _plans(db, scope, GAPS_STRATEGY, "@gaps", "result:")
        decision_rows = _plans(db, scope, "decision", "@decision", DECISION_KEY)
        config = db.execute("""SELECT configuration FROM engine2_strategy_runs WHERE session_id=? AND job_id=?
            AND strategy=?""", (*scope, GAPS_STRATEGY)).fetchone()
        run = db.execute("SELECT request FROM discovery_runs WHERE job_id=?", (scope[1],)).fetchone() \
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_runs'").fetchone() else None
    if not gaps_rows:
        raise ValueError("run the fast path first")
    if not decision_rows:
        raise ValueError("run the fast path first: no stored decision")
    if len(decision_rows) > 1:
        raise ValueError("the job holds several fast-path decisions; verify one snapshot at a time")
    decision = DecisionResult.model_validate_json(decision_rows[0][1])
    # `gaps/literature.py` keys its result by the snapshot it was given: the decision's final snapshot.
    # The result's own `snapshot_id` can be later (limitation reads rebuild it), so match by the key.
    expected = "result:" + stable_key(decision.idea, decision.final_snapshot_id)
    matches = [(key, GapDiscoveryResult.model_validate_json(payload)) for key, payload in gaps_rows
               if key == expected]
    if len(matches) != 1:
        raise ValueError(f"no single stored gap result matches the decision snapshot {decision.final_snapshot_id}"
                         f" ({len(matches)} found)")
    key, gaps = matches[0]
    if (gaps.session_id, gaps.job_id) != scope or (decision.session_id, decision.job_id) != scope:
        raise ValueError("the stored fast-path result belongs to another session or job")
    request = DiscoveryRequest.model_validate_json(run[0]) if run else None
    return FastPathInput(decision=decision, gaps=gaps, gaps_key=key, idea=decision.idea, request=request,
                         settings_fingerprint=config[0] if config else "")


class VerificationLedger:
    """Engine 5's ledger entries, call counter and persisted time for one (session, job)."""

    def __init__(self, repo: AcquisitionRepository, model_identity: str, settings: StrategySettings, *,
                 clock: Callable[[], float] = time):
        self.repo = repo
        self.scope = repo.scope
        self.settings = settings
        self.clock = clock
        self.started = clock()
        self._recorded_here = 0.0   # seconds recorded by this invocation (already inside `clock() - started`)
        self.configuration = stable_key(REVISION, model_identity, settings.model_dump_json())
        with worker_slot(repo.jobs.path):
            # The same configuration `structured_call` derives for revision `verification-v1`.
            StrategyStore(repo, STRATEGY, self.configuration, settings)

    def get(self, document: str, operation: str):
        with self.repo.jobs.connect() as db:
            row = db.execute("""SELECT payload FROM engine2_strategy_plans WHERE session_id=? AND job_id=?
                AND strategy=? AND document_id=? AND operation=?""",
                             (*self.scope, STRATEGY, document, operation)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, document: str, operation: str, payload):
        """Insert-or-ignore: the first stored payload wins and is returned."""
        return self.put_many([(document, operation, payload)])[0]

    def put_many(self, entries) -> list:
        """Write all entries in one transaction (all or none) and return the stored payloads."""
        entries = list(entries)
        rows = [(*self.scope, STRATEGY, document, operation, json.dumps(payload))
                for document, operation, payload in entries]
        with worker_slot(self.repo.jobs.path), self.repo.jobs.write() as db:
            db.executemany("INSERT OR IGNORE INTO engine2_strategy_plans VALUES (?, ?, ?, ?, ?, ?)", rows)
            stored = [db.execute("""SELECT payload FROM engine2_strategy_plans WHERE session_id=? AND job_id=?
                AND strategy=? AND document_id=? AND operation=?""", row[:5]).fetchone()[0] for row in rows]
        return [json.loads(item) for item in stored]

    def entries(self, document: str, prefix: str = "") -> dict:
        with self.repo.jobs.connect() as db:
            return {key: json.loads(payload) for key, payload in _plans(db, self.scope, STRATEGY, document, prefix)}

    def _calls(self):
        marks = ",".join("?" * len(STRATEGIES))
        with self.repo.jobs.connect() as db:
            return db.execute(f"""SELECT status, reply, input_reserved, output_reserved, cost_reserved
                FROM engine2_strategy_calls WHERE session_id=? AND job_id=? AND strategy IN ({marks})""",
                              (*self.scope, *STRATEGIES)).fetchall()

    def calls_used(self) -> int:
        """Every Engine 5 call row (settled, failed, pending or unresolved) counts against the cap."""
        return len(self._calls())

    def usage(self) -> LedgerUsage:
        inputs = outputs = unresolved = 0
        costs = []
        for row in self._calls():
            reply = InferenceReply.model_validate_json(row["reply"]) if row["reply"] else None
            if row["status"] in {"pending", "unresolved"} or (reply is not None and reply.error in UNRESOLVED_ERRORS):
                unresolved += 1
            if reply is not None and reply.input_tokens is not None and reply.output_tokens is not None:
                inputs += reply.input_tokens
                outputs += reply.output_tokens
                costs.append(self.settings.estimate(reply.input_tokens, reply.output_tokens,
                                                    min(reply.cached_input_tokens, reply.input_tokens)))
            else:
                inputs += row["input_reserved"]
                outputs += row["output_reserved"]
                costs.append(row["cost_reserved"])
        cost = None if any(item is None for item in costs) else round(sum(costs), 6)
        return LedgerUsage(calls=len(costs), input_tokens=inputs, output_tokens=outputs,
                           unresolved_calls=unresolved, estimated_cost=cost)

    def record_stage(self, stage: str, round_number: int, seconds: float) -> float:
        """Persist one finished stage's seconds. A replayed stage keeps its first recorded value."""
        operation = f"{ELAPSED}{round_number}:{stage}"
        fresh = self.get(DOCUMENT, operation) is None
        stored = self.put(DOCUMENT, operation, {"seconds": round(max(0.0, seconds), 3)})["seconds"]
        if fresh:
            self._recorded_here += stored
        return stored

    def recorded_seconds(self) -> float:
        return sum(item["seconds"] for item in self.entries(DOCUMENT, ELAPSED).values())

    def elapsed(self) -> float:
        """Recorded stage seconds of earlier invocations plus the time since this invocation started."""
        earlier = self.recorded_seconds() - self._recorded_here
        return earlier + max(0.0, self.clock() - self.started)

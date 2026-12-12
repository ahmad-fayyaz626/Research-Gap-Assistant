"""Read-only audit tools for recorded Engine 5 runs (EV-T13, handover).

    python -m research_gap.verification.audit refinalize RUN_DIR OUT.json
    python -m research_gap.verification.audit replay-check RUN_DIR OUT.json
    python -m research_gap.verification.audit historical OUT.json RUN_DIR [RUN_DIR ...]

`RUN_DIR` holds the job database `jobs.sqlite3` of one finished run (as `.local/live-ev12v2-4a-…`). Every
command works on a temporary copy: no model is called, nothing is sent over the network, and the run
folder is never written. Each command checks this itself and reports the SHA-256 of the original
database before and after.

- `refinalize` (the D-T12-1 check): re-runs only `Reconciler.finalize` with the current code over the
  stored ledger, with the stored `final` hidden and every write kept in memory. It reports the stored and
  recomputed final decisions per gap.
- `replay-check`: runs `run_verification` on the copy with a model that fails on any dispatch. A finished
  run must return its stored result with 0 new call rows and 0 new ledger rows.
- `historical`: both checks over several runs (`refinalize` only for runs recorded with the
  adjudicator, EV-T12 on), with
  the SHA-256 of every original database before and after the whole pass, in one report. The report
  holds hashes, counts, gap IDs and reason codes only: no paper text, idea or quote. This is the tracked
  form of the `.local/dt121-refinalize-2026-12-12/` check (EV-T13, handover reproducibility).
- `dataset_items(set, RUN_DIR)` (a function): rebuilds the historical items of `engine5-adjudication-v2`,
  i.e. what the adjudicator is given for every recorded proposal, with the recorded model output. It
  raises if the rebuilt quote list differs from the recorded one. Manual labels are not derived here.

The live settings (`RG_ENGINE2_SETTINGS`, read like the CLI) are needed by `replay-check` only, to open the
ledger under the run's own configuration. Credentials are never read or printed by these commands.
"""

import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path

from ..acquisition.repository import AcquisitionRepository
from ..jobs.contracts import JobIds
from ..jobs.repository import JobRepository
from .store import DOCUMENT, STRATEGIES

DATABASE = "jobs.sqlite3"
ORDER = ((1, "plan"), (1, "reassess"), (2, "plan"), (2, "reassess"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def copied(run: Path):
    """A temporary copy of the run's database, its repository, and the original's hash (checked after)."""
    original = run / DATABASE
    before = sha256(original)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        work = Path(folder) / DATABASE
        shutil.copy(original, work)
        with closing_db(work) as db:
            session, job = db.execute("SELECT session_id, id FROM jobs").fetchone()
        repo = AcquisitionRepository(JobRepository(work), JobIds(session_id=session, job_id=job))
        yield work, repo, before
    if sha256(original) != before:
        raise RuntimeError(f"the original database changed: {original}")


@contextmanager
def closing_db(path: Path, readonly: bool = False):
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) if readonly else sqlite3.connect(path)
    try:
        yield db
    finally:
        db.close()


def table_digest(path: Path) -> dict:
    """Row counts and a content hash of the call and ledger tables (strategy rows of Engine 5 only)."""
    found = {}
    with closing_db(path, readonly=True) as db:
        marks = ",".join("?" * len(STRATEGIES))
        for table in ("engine2_strategy_calls", "engine2_strategy_plans", "engine2_strategy_runs"):
            rows = db.execute(f"SELECT * FROM {table} WHERE strategy IN ({marks}) ORDER BY 1, 2, 3, 4",
                              STRATEGIES).fetchall()
            found[table] = {"rows": len(rows),
                            "sha256": hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()}
        found["all_call_rows"] = db.execute("SELECT count(*) FROM engine2_strategy_calls").fetchone()[0]
    return found


def stored_entries(path: Path, scope) -> dict:
    with closing_db(path, readonly=True) as db:
        rows = db.execute("""SELECT operation, payload FROM engine2_strategy_plans WHERE session_id=? AND job_id=?
            AND strategy='verification' AND document_id=?""", (*scope, DOCUMENT)).fetchall()
    return {operation: json.loads(payload) for operation, payload in rows}


def stored_result(entries: dict) -> dict:
    results = [value for key, value in entries.items() if key.startswith("result:")]
    if len(results) != 1:
        raise ValueError(f"expected one stored Engine 5 result, found {len(results)}")
    return results[0]


def default_index_key() -> str:
    from ..rag.contracts import ChunkConfig
    from ..reranking_evaluation import _verify_lock
    from .__main__ import LOCK
    return ChunkConfig.model_validate(_verify_lock(LOCK)["chunk_config"]).key


# --- refinalize (D-T12-1) ---------------------------------------------------------------------------------

class ReadOnlyLedger:
    """The stored Engine 5 entries; the stored `final` is hidden; writes stay in memory."""

    def __init__(self, entries: dict):
        self.rows = dict(entries)
        self.stored_final = self.rows.pop("final")
        self.written = []

    def get(self, document, operation):
        assert document == DOCUMENT
        return self.rows.get(operation)

    def entries(self, document, prefix=""):
        assert document == DOCUMENT
        return {key: value for key, value in self.rows.items() if key.startswith(prefix)}

    def put_many(self, entries):
        stored = []
        for _, operation, payload in entries:
            payload = json.loads(json.dumps(payload))
            self.rows[operation] = payload
            self.written.append(operation)
            stored.append(payload)
        return stored


def refinalize(run: Path, index_config_key: str | None = None) -> dict:
    from ..comparison.engine2_adapter import load_comparison_input
    from .reconciler import Reconciler, starting
    from .store import load_fast_path

    key = index_config_key or default_index_key()
    with copied(run) as (work, repo, before):
        digest_before = table_digest(work)
        entries = stored_entries(work, repo.scope)
        result = stored_result(entries)
        data = load_comparison_input(repo, corpus_id=result["final_corpus_id"], index_config_key=key)
        ledger = ReadOnlyLedger(entries)
        reconciler = Reconciler(ledger, starting(load_fast_path(repo).gaps))
        last_round = max((item["round_number"] for item in result["rounds"]), default=0)
        new = reconciler.finalize(data, last_round=last_round, stop_reason=result["stop_reason"])
        digest_after = table_digest(work)
    old = ledger.stored_final["final"]
    gaps = {}
    for gap, decision in new.items():
        now, then = decision.model_dump(mode="json"), old[gap]
        gaps[gap] = {"stage": now["stage"], "outcome": now["decision"]["outcome"], "retention": now.get("retention"),
                     "stored_codes": then["reason_codes"], "recomputed_codes": now["reason_codes"],
                     "other_fields_identical": ({k: v for k, v in now.items() if k != "reason_codes"}
                                                == {k: v for k, v in then.items() if k != "reason_codes"})}
    return {"run": run.name, "original_sha256": before, "tables_unchanged": digest_before == digest_after,
            "call_rows": digest_after["all_call_rows"], "writes_kept_in_memory": ledger.written,
            "rules": result.get("rules"), "gaps": gaps}


# --- replay check ---------------------------------------------------------------------------------------

class NoDispatch:
    """A model with the run's identity that fails the check on any dispatch."""

    def __init__(self, identity: str, route: str):
        self.identity, self.route = identity, route
        self.dispatched = 0

    def input_size(self, payload) -> int:
        return len(json.dumps(payload))

    def complete(self, payload, timeout, **_):
        self.dispatched += 1
        raise AssertionError("a replay must not dispatch a model call")


EV_T13_FIELDS = {"rules", "gap_form", "stated_absence", "evidence_key", "inconsistent_with"}


def without_new_fields(dump: dict) -> dict:
    """The result as serialised before EV-T13: drop the EV-T13 keys, which must be at their defaults."""
    dump = json.loads(json.dumps(dump))
    if dump.pop("rules", None) is not None:
        raise ValueError("a result recorded before EV-T13 has no rule set")
    for outcome in dump.get("rounds", ()):
        if outcome.pop("labels", []):
            raise ValueError("a result recorded before EV-T13 has no label maps")
        for record in outcome.get("adjudications", ()):
            for name in EV_T13_FIELDS:
                if record.pop(name, None) is not None:
                    raise ValueError(f"a record stored before EV-T13 has {name}")
    return dump


def differences(stored, replayed, path: str = "") -> list[str]:
    """Where the replayed JSON differs from the stored JSON (paths; keys present on one side only)."""
    found = []
    if isinstance(stored, dict) and isinstance(replayed, dict):
        for key in sorted(set(stored) | set(replayed), key=str):
            where = f"{path}.{key}" if not path.endswith("final") else f"{path}.<gap>"
            if key not in stored:
                found.append(f"{where} added: {json.dumps(replayed[key])[:40]}")
            elif key not in replayed:
                found.append(f"{where} missing")
            else:
                found.extend(differences(stored[key], replayed[key], where))
    elif isinstance(stored, list) and isinstance(replayed, list) and len(stored) == len(replayed):
        for one, other in zip(stored, replayed):
            found.extend(differences(one, other, f"{path}[]"))
    elif stored != replayed:
        found.append(f"{path} changed")
    return sorted(set(found))


def replay_check(run: Path, settings=None, identity: str | None = None) -> dict:
    from .contracts import VerificationResult
    from .workflow import run_verification

    if settings is None:
        from .__main__ import settings_from_environment
        settings = settings_from_environment()
    with copied(run) as (work, repo, before):
        digest_before = table_digest(work)
        entries = stored_entries(work, repo.scope)
        stored = stored_result(entries)
        model = NoDispatch(identity or stored["model"], settings.model)
        result = run_verification(repo=repo, model=model, settings=settings, acquisition=None, index=None,
                                  index_config_key="unused-for-a-finished-run", providers=(), ranker=None)
        digest_after = table_digest(work)
        entries_after = stored_entries(work, repo.scope)
    replayed = result.model_dump(mode="json")
    report = {"run": run.name, "original_sha256": before, "dispatched": model.dispatched,
              "call_rows_before": digest_before["engine2_strategy_calls"]["rows"],
              "call_rows_after": digest_after["engine2_strategy_calls"]["rows"],
              "ledger_rows_before": digest_before["engine2_strategy_plans"]["rows"],
              "ledger_rows_after": digest_after["engine2_strategy_plans"]["rows"],
              "tables_unchanged": digest_before == digest_after,
              "ledger_entries_unchanged": entries == entries_after,
              "result_equal_to_stored": result == VerificationResult.model_validate(stored),
              "rules": replayed.get("rules"), "model_calls": replayed["model_calls"]}
    if stored.get("rules") is None:
        report["identical_to_stored_json_without_new_fields"] = without_new_fields(replayed) == stored
    log = run / "logs" / "verify.json"
    if log.exists():
        logged = json.loads(log.read_text(encoding="utf-8"))
        report["log_sha256"] = sha256(log)
        if stored.get("rules") is None:
            report["identical_to_logged_json_without_new_fields"] = without_new_fields(replayed) == logged
            # Fields added by later tasks appear in the replay at their defaults; anything else would be a change.
            report["differences_from_logged_json"] = differences(logged, without_new_fields(replayed))
    return report


# --- dataset (engine5-adjudication-v2, historical items) ------------------------------------------------

def dataset_items(set_name: str, run: Path, index_config_key: str | None = None,
                  readjudications: dict | None = None) -> list[dict]:
    """Every recorded proposal of one run, as the adjudicator (v2/v3 payload, quotes up to 1,500 characters)
    receives it, with the recorded adjudication. Raises if the rebuilt quote list differs from the record."""
    from ..comparison.engine2_adapter import load_comparison_input
    from ..comparison.repository import ComparisonRepository
    from ..contracts import CandidateRevision
    from .adjudicator import QUOTE_CHARACTERS, _quotes, adjudication_payload, evidence_studies
    from .contracts import Adjudication, CriticDecision
    from .critic import CriticRound, Judgement, scoped_brief

    key = index_config_key or default_index_key()
    items = []
    with copied(run) as (work, repo, before):
        entries = stored_entries(work, repo.scope)
        result = stored_result(entries)
        with closing_db(work, readonly=True) as db:
            idea = json.loads(db.execute("SELECT request FROM sessions").fetchone()[0])["idea"]
        revisions = {item["id"]: CandidateRevision.model_validate(item) for item in result["revisions"]}
        introduced = {}
        for stage_key in ORDER:
            for item in entries.get(f"round:{stage_key[0]}:{stage_key[1]}", {}).get("revisions", []):
                introduced.setdefault(item["id"], stage_key)
        for stage_key in ORDER:
            round_number, stage = stage_key
            entry = entries.get(f"round:{round_number}:{stage}")
            if not entry or not entry.get("proposed"):
                continue
            if stage == "plan":
                previous = result["rounds"][round_number - 2] if round_number > 1 else None
                snapshot_id = previous["snapshot_id_after"] if previous else result["starting_snapshot_id"]
                corpus_id = previous["corpus_id_after"] if previous else result["starting_corpus_id"]
            else:
                snapshot_id = result["rounds"][round_number - 1]["snapshot_id_after"]
                corpus_id = result["rounds"][round_number - 1]["corpus_id_after"]
            snapshot = ComparisonRepository(repo).get(snapshot_id)
            data = load_comparison_input(repo, corpus_id=corpus_id, index_config_key=key)
            studies = evidence_studies(data)
            proposed = [CriticDecision.model_validate(item) for item in entry["proposed"]]
            judged = [revisions[item.decision.revision_id] for item in proposed]
            cited = {studies[e] for item in proposed for e in (*item.decision.supporting_ids,
                                                               *item.decision.conflicting_ids) if e in studies}
            brief = scoped_brief(snapshot, data, idea, judged, examined=cited)
            visible = [rev for rid, rev in revisions.items() if rid not in introduced or introduced[rid] < stage_key]
            built = []
            for revision, decision in zip(judged, proposed):
                chain = {e for other in visible if other.gap_id == revision.gap_id for e in other.evidence_ids}
                source = {studies[e] for e in chain if e in studies}
                judgement = Judgement(revision, decision, (), None)
                built.append((judgement, _quotes(judgement, brief, source)))
            payload = adjudication_payload(built, brief, QUOTE_CHARACTERS)
            records = {item["revision_id"]: Adjudication.model_validate(item) for item in entry["adjudications"]}
            for (judgement, quoted), shown in zip(built, payload["items"]):
                record = records[judgement.revision.id]
                decision = judgement.decision
                ident = f"{set_name}:{run.name}:{decision.gap_id[:4]}:r{round_number}:{stage}"
                # The rebuilt quote list must equal the one the current (v2) adjudicator recorded: the in-run
                # record for runs made with it, else the recorded v2 re-adjudication (set 1 ran before T12-20).
                again = (readjudications or {}).get(ident)
                reference = ([Adjudication.model_validate(again[0]["record"]).quotes] if again else [record.quotes])[0]
                rebuilt = [(quote.quote, quote.study_id, tuple(quote.evidence_ids), quote.side) for quote, _ in quoted]
                kept = [(quote.quote, quote.study_id, tuple(quote.evidence_ids), quote.side) for quote in reference]
                if rebuilt != kept:
                    raise ValueError(f"{run.name} r{round_number} {stage}: rebuilt quotes differ from the record")
                shown = {**shown, "number": 1}
                items.append({
                    "id": ident, "origin": "historical",
                    "provenance": {"set": set_name, "run": run.name, "database_sha256": before,
                                   "gap_id": decision.gap_id, "revision_id": judgement.revision.id,
                                   "round": round_number, "stage": stage, "snapshot_id": snapshot_id,
                                   "corpus_id": corpus_id},
                    "idea": idea,
                    "proposed": {"outcome": decision.decision.outcome, "evidence_tier": decision.evidence_tier,
                                 "reason_codes": list(decision.reason_codes)},
                    "adjudicator_input": shown,
                    "quote_identity": [{"id": quote.quote, "study_id": quote.study_id, "version_id": ref.version_id,
                                        "evidence_ids": list(quote.evidence_ids), "side": quote.side}
                                       for quote, ref in quoted],
                    "model_generated": {"in_run": record.model_dump(mode="json", exclude=EV_T13_FIELDS),
                                        **({"readjudication_v2": readjudications[ident]}
                                           if readjudications and ident in readjudications else {})}})
    return items


def historical(runs: list[Path], settings=None) -> dict:
    """`replay_check` on every run and `refinalize` on every run with adjudications (see the module doc)."""
    if settings is None:
        from .__main__ import settings_from_environment
        settings = settings_from_environment()
    before = {run.name: sha256(run / DATABASE) for run in runs}
    report = {"runs": {}}
    for run in runs:
        entry = {"replay": replay_check(run, settings=settings)}
        # Runs recorded with the adjudicator (EV-T12 on); older results have no `adjudications` field.
        if any("adjudications" in item for item in stored_result(stored_entries_of(run))["rounds"]):
            entry["refinalize"] = refinalize(run)
        report["runs"][run.name] = entry
    after = {run.name: sha256(run / DATABASE) for run in runs}
    report["originals_sha256"] = before
    report["originals_unchanged"] = before == after
    replays = [entry["replay"] for entry in report["runs"].values()]
    report["summary"] = {
        "runs": len(runs), "dispatched": sum(item["dispatched"] for item in replays),
        "new_call_rows": sum(item["call_rows_after"] - item["call_rows_before"] for item in replays),
        "new_ledger_rows": sum(item["ledger_rows_after"] - item["ledger_rows_before"] for item in replays),
        "results_equal_to_stored": sum(bool(item["result_equal_to_stored"]) for item in replays),
        "refinalized": sum("refinalize" in entry for entry in report["runs"].values()),
        "refinalize_other_fields_identical": all(
            gap["other_fields_identical"] for entry in report["runs"].values()
            for gap in entry.get("refinalize", {}).get("gaps", {}).values())}
    return report


def stored_entries_of(run: Path) -> dict:
    with copied(run) as (work, repo, _):
        return stored_entries(work, repo.scope)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m research_gap.verification.audit", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("refinalize", "replay-check"):
        command = commands.add_parser(name)
        command.add_argument("run", type=Path)
        command.add_argument("out", type=Path)
    command = commands.add_parser("historical")
    command.add_argument("out", type=Path)
    command.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.command == "historical":
        report = historical(args.runs)
    else:
        report = refinalize(args.run) if args.command == "refinalize" else replay_check(args.run)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

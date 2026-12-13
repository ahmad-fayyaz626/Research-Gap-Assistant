"""Session-scoped projections. No network or model calls."""
import json
from functools import lru_cache

from ..acquisition.repository import AcquisitionRepository
from ..comparison.engine2_adapter import load_comparison_input
from ..jobs.worker import worker_slot
from .map import live_map
from ..understanding.preliminary import job_studies


def progress(run):
    view = run.summary()
    job = run.repo.view(run.ids)
    events = []
    for name in ("discovery", "gaps", "verify"):
        path = run.folder / (name + ".log")
        if not path.is_file():
            continue
        for line in path.read_bytes().splitlines():
            if not line.startswith(b"{"):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and ("stage" in row or row.get("event") == "model_call"):
                events.append({k: row[k] for k in ("event", "schema", "outcome", "stage", "seconds",
                                                   "round", "selected", "indexed", "calls") if k in row}
                              | {"phase": name})
    with run.repo.connect() as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        def count(table):
            if table not in tables:
                return 0
            if table == "discovery_attempts":
                return db.execute("SELECT count(*) FROM discovery_attempts WHERE job_id=? AND kind='provider'",
                                  (run.ids.job_id,)).fetchone()[0]
            return db.execute(f"SELECT count(*) FROM {table} WHERE session_id=? AND job_id=?",
                              (run.ids.session_id, run.ids.job_id)).fetchone()[0]
        counts = {t: count(t) for t in ("source_documents", "passages", "engine2_strategy_calls",
                                        "discovery_attempts", "document_indexes")}
        network = live_map(run, db, tables, job) if view["status"] == "running" else None
    d = job.discovery
    return {**view, "network": network, "events": events, "counts": counts, "detail": job.stage, "coverage": job.coverage,
            "question": d.question if d else None, "selected": job.selected_studies,
            "discovery_ready": job.status == "completed", "error": job.error,
            "gaps_ready": (run.folder / "gaps.json").exists() and view["stage"] != "gaps"}


@lru_cache(maxsize=4)
def snapshot(run, snapshot_id):
    repo = AcquisitionRepository(run.repo, run.ids)
    with worker_slot(run.repo.path), run.repo.connect() as db:
        row = db.execute("""SELECT payload FROM comparison_snapshots
                         WHERE session_id=? AND job_id=? AND snapshot_id=?""",
                         (*repo.scope, snapshot_id)).fetchone()
        if not row:
            raise ValueError("Missing comparison")
        data = json.loads(row[0])
        source = load_comparison_input(repo, corpus_id=data["corpus_id"], index_config_key=data["index_config_key"])
        papers = [p.model_dump(mode="json") for p in job_studies(repo)]
    citations = {}
    for study in source.studies:
        versions = {v.version_id: v for v in study.versions}
        spans = [o.span for o in study.observations] + [s for c in study.claims for s in c.citations]
        for span in spans:
            if span.resolved:
                version = versions[span.version_id]
                citations[span.evidence_id] = {**span.model_dump(mode="json"), "title": version.title,
                                               "kind": version.kind, "reviewed": version.peer_reviewed,
                                               "access": version.availability, "parsing": version.parsing}
    return data, papers, citations


def verification_matches(db, ids, verify, rows):
    """Only link selected studies to the revision and side that retrieved them."""
    if not verify.get("rounds") or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='engine2_strategy_plans'").fetchone():
        return []
    from ..verification.search import CriticSearch
    from ..verification.store import DOCUMENT, STRATEGY
    corpus = {row["study_id"] for row in rows}
    revisions = {r["id"]: r["gap_id"] for r in verify["revisions"]}
    matches = []
    for stage in verify["rounds"]:
        number = stage["round_number"]
        saved = db.execute("""SELECT json_extract(payload, '$.hits') FROM engine2_strategy_plans
                              WHERE session_id=? AND job_id=? AND strategy=? AND document_id=? AND operation=?""",
                           (ids.session_id, ids.job_id, STRATEGY, DOCUMENT, CriticSearch.selection_key(number))).fetchone()
        if not saved or not saved[0]:
            continue
        hits = json.loads(saved[0])
        for query in stage["queries"]:
            revision, side = query["revision_id"], query["side"]
            if revision not in revisions:
                continue
            for study, origins in hits.items():
                if study in corpus and f"{revision}:{side}" in origins:
                    matches.append(dict(study_id=study, gap_id=revisions[revision], revision_id=revision,
                                        side=side, round=number))
    return matches


def report(run):
    discovery = run.repo.view(run.ids).discovery
    if discovery is None:
        return {}
    d = discovery.model_dump(mode="json")
    gaps, verify = run.result("gaps"), run.result("verify")
    result = dict(papers=d["selected"], coverage=d["coverage"], gaps=gaps, verify=verify,
                  model=d["model"], tokens=d["model_tokens"], calls=d["model_calls"], rows=[], edges=[])
    if run.state["status"] in ("running", "queued"):
        return result
    sid = verify.get("final_snapshot_id") or gaps.get("final_snapshot_id")
    if sid:
        data, papers, _ = snapshot(run, sid)
        result.update(papers=papers, rows=data["matrix"]["rows"], edges=data["edges"],
                      corpus=data["corpus_id"], snapshot=sid)
    with run.repo.connect() as db:
        if sid:
            result["matches"] = verification_matches(db, run.ids, verify, result["rows"])
            result["failed"] = db.execute("""SELECT count(*) FROM source_documents
                WHERE session_id=? AND job_id=? AND json_extract(outcome,'$.document.parsing')='failed'""",
                (run.ids.session_id, run.ids.job_id)).fetchone()[0]
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='engine2_strategy_calls'").fetchone():
            rows = db.execute("""SELECT reply FROM engine2_strategy_calls WHERE session_id=? AND job_id=?""",
                              (run.ids.session_id, run.ids.job_id)).fetchall()
            result["calls"] += len(rows)
            for row in rows:
                reply = json.loads(row[0]) if row[0] else {}
                result["tokens"] += (reply.get("input_tokens") or 0) + (reply.get("output_tokens") or 0)
    return result

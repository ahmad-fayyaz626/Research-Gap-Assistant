"""Read-only timing report for a saved, single-job demonstration directory."""

import argparse
from contextlib import closing
from itertools import groupby
import json
import math
from pathlib import Path
import sqlite3
from time import perf_counter


def breakdown(times, result, critic):
    rows = {"discovery": times["discovery"]}
    for stage in result["stages"]:
        name = stage["stage"]
        if name == "verification":
            name = "evidence_checks"
        if name not in {"screen", "acquire", "index", "compare", "decision", "evidence_checks", "gaps"} or name in rows:
            raise ValueError("Unknown or duplicate stage")
        rows[name] = stage["seconds"]
    if (critic is not None) != ("verify" in times):
        raise ValueError("Engine 5 output and timing must be supplied together")
    if critic is not None:
        if any(result[key] != critic[key] for key in ("session_id", "job_id")):
            raise ValueError("Engine 5 belongs to a different run")
        rows["engine5"] = times["verify"]
    if any(not math.isfinite(t) or t < 0 for t in (*times.values(), *rows.values())) or times["total"] == 0:
        raise ValueError("Invalid run duration")
    processes = times["discovery"] + times["gaps"] + times.get("verify", 0)
    # The runner rounds each stage independently to hundredths of a second.
    if processes > times["total"] + 0.02 or sum(rows.values()) > processes + 0.05:
        raise ValueError("Timers overlap or include replayed work")
    rows["unattributed"] = round(max(0, times["total"] - sum(rows.values())), 2)
    return dict(sorted(rows.items(), key=lambda item: -item[1]))


def batches(records):
    for _, group in groupby(records, key=lambda row: row[0]):
        batch = []
        for _, payload in group:
            batch.append(json.loads(payload)["quote"])
            if len(batch) == 64:
                yield batch
                batch = []
        if batch:
            yield batch


def probe(db, scope):
    from .embeddings import LocalSentenceEncoder
    from .rag.contracts import ChunkConfig
    from .reranking_evaluation import _verify_lock
    from .verification.__main__ import LOCK

    config = ChunkConfig.model_validate(_verify_lock(LOCK)["chunk_config"])
    records = db.execute(
        """SELECT document_id, payload FROM passages
           WHERE session_id=? AND job_id=? AND config_key=? ORDER BY document_id, ordinal""",
        (*scope, config.key),
    )
    samples = list(batches(records))
    if not samples:
        raise ValueError("No passages for the locked embedding configuration")
    encoder = LocalSentenceEncoder(*config.embedding_identity.split("@"))
    started = perf_counter()
    encoder.encode_passages(["warm-up"], max_content_tokens=config.max_tokens)
    warmed = perf_counter()
    for batch in samples:
        encoder.encode_passages(batch, max_content_tokens=config.max_tokens)
    return dict(encoding_seconds=round(perf_counter() - warmed, 2),
                warmup_seconds=round(warmed - started, 2), batches=len(samples),
                passages=sum(map(len, samples)))


def report(folder, measure=False):
    times = json.loads((folder / "timing.json").read_bytes())
    result = json.loads((folder / "gaps.json").read_bytes())
    verify = folder / "verify.json"
    critic = json.loads(verify.read_bytes()) if verify.exists() else None
    rows = breakdown(times, result, critic)
    scope = result["session_id"], result["job_id"]
    uri = (folder / "jobs.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        record = db.execute(
            """SELECT d.result FROM discovery_runs d JOIN jobs j ON j.id=d.job_id
               WHERE j.session_id=? AND j.id=?""", scope
        ).fetchone()
        if not record or not record[0]:
            raise ValueError("Missing matching discovery result")
        discovery = json.loads(record[0])
        parser_time = db.execute(
            "SELECT sum(elapsed_seconds) FROM parser_attempts WHERE session_id=? AND job_id=?", scope
        ).fetchone()[0]
        passages = db.execute(
            """SELECT json_extract(s.outcome, '$.document.availability'), count(*)
               FROM source_documents s JOIN passages p USING(session_id, job_id, document_id)
               WHERE s.session_id=? AND s.job_id=? GROUP BY 1""", scope
        ).fetchall()
        total = times["total"]
        data = dict(total_seconds=total, discovery_coverage=discovery["status"],
                    selected=len(discovery["selected"]), screened=len(result["screened_study_ids"]),
                    candidates=len((result["gaps"] or {}).get("candidates", [])),
                    engine5=critic["status"] if critic else "no_result",
                    stored_passages_by_access=dict(passages),
                    parser_seconds_within_run=round(parser_time, 2) if parser_time is not None else None,
                    stages={name: dict(seconds=t, percent=round(100 * t / total, 1)) for name, t in rows.items()})
        if measure:
            data["separate_offline_probe"] = probe(db, scope)
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--probe-encoding", action="store_true", help="Time the cached local model on saved passages")
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.folder, args.probe_encoding), indent=2))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        parser.error(f"Cannot profile this run ({type(exc).__name__}). Check the run files and model cache.")


if __name__ == "__main__":
    main()

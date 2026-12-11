"""Engine 3 command line: list-corpora | build | show (final plan §7.8).

    python -m research_gap.comparison list-corpora --database DB --session-id S --job-id J
    python -m research_gap.comparison build --database DB --session-id S --job-id J --corpus-id C
    python -m research_gap.comparison show --database DB --session-id S --job-id J --corpus-id C [--snapshot-id ID]

`--corpus-id` is always explicit. The index configuration key comes from the checked-in v3 profile
lock, as in Engine 2. Output is JSON on stdout. Quotes appear only in `show`. Engine 3 makes no
model calls.
"""

import argparse
import json
import sys
from pathlib import Path

LOCK = Path("evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json")


def locked_index_config_key() -> str:
    from ..rag.contracts import ChunkConfig
    from ..reranking_evaluation import _verify_lock

    return ChunkConfig.model_validate(_verify_lock(LOCK)["chunk_config"]).key


def _summary(snapshot, *, replayed: bool) -> dict:
    statuses = {}
    for row in snapshot.matrix.rows:
        for cell in row.cells.values():
            statuses[cell.status] = statuses.get(cell.status, 0) + 1
    return {"snapshot_id": snapshot.snapshot_id, "sequence": snapshot.sequence, "replayed": replayed,
            "corpus_id": snapshot.corpus_id, "input_digest": snapshot.input_digest,
            "config_digest": snapshot.config_digest, "rows": len(snapshot.matrix.rows),
            "cell_statuses": dict(sorted(statuses.items())), "edges": len(snapshot.edges),
            "conflicts": [{"conflict_id": item.conflict_id, "kind": item.kind, "study_a": item.study_a,
                           "study_b": item.study_b, "requires_review": item.requires_review}
                          for item in snapshot.conflicts],
            "support_counts": len(snapshot.support_counts),
            "unknown_summary": snapshot.unknown_summary.model_dump(mode="json"),
            "handoff_discrepancies": len(snapshot.handoff_discrepancies), "diagnostics": list(snapshot.diagnostics),
            "model_calls": snapshot.usage.model_calls}


def main(argv: list[str] | None = None) -> int:
    from ..acquisition.repository import AcquisitionRepository
    from ..jobs.contracts import JobIds
    from ..jobs.repository import JobRepository
    from .engine import ComparisonEngine
    from .repository import ComparisonRepository

    parser = argparse.ArgumentParser(prog="python -m research_gap.comparison", description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("list-corpora", "build", "show"))
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--corpus-id")
    parser.add_argument("--snapshot-id")
    args = parser.parse_args(argv)
    if args.command != "list-corpora" and not args.corpus_id:
        parser.error(f"{args.command} requires --corpus-id")
    if not args.database.exists():
        parser.error(f"database not found: {args.database}")
    jobs = JobRepository(args.database)
    ids = JobIds(session_id=args.session_id, job_id=args.job_id)

    if args.command == "list-corpora":
        with jobs.connect() as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            rows = db.execute("""SELECT corpus_id, document_ids FROM corpus_snapshots WHERE session_id=? AND job_id=?
                                 ORDER BY corpus_id""", (ids.session_id, ids.job_id)).fetchall() \
                if "corpus_snapshots" in tables else []
        print(json.dumps([{"corpus_id": row[0], "documents": len(json.loads(row[1]))} for row in rows]))
        return 0

    if args.command == "show":
        with jobs.connect() as db:
            built = db.execute("""SELECT 1 FROM sqlite_master WHERE type='table'
                                  AND name='comparison_snapshots'""").fetchone()
        if built is None:  # never create tables from a read command
            print(json.dumps({"error": "snapshot_not_found", "corpus_id": args.corpus_id,
                              "snapshot_id": args.snapshot_id}), file=sys.stderr)
            return 1
    repo = AcquisitionRepository(jobs, ids)
    if args.command == "build":
        snapshot, replayed = ComparisonEngine().run(repo, args.corpus_id, locked_index_config_key())
        print(json.dumps(_summary(snapshot, replayed=replayed), ensure_ascii=False))
        return 0

    store = ComparisonRepository(repo)
    snapshot = store.get(args.snapshot_id) if args.snapshot_id else store.latest(args.corpus_id)
    if snapshot is None or snapshot.corpus_id != args.corpus_id:
        print(json.dumps({"error": "snapshot_not_found", "corpus_id": args.corpus_id,
                          "snapshot_id": args.snapshot_id}), file=sys.stderr)
        return 1
    print(json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

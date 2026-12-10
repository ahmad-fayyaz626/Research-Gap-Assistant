"""Compare offline cross-encoder orders with the exact locked hybrid policy."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import mean
from time import monotonic, perf_counter, process_time
from unittest.mock import patch

from .acquisition.repository import AcquisitionRepository
from .adaptive_evaluation import _available, _deny, _matches
from .embeddings import LocalSentenceEncoder
from .hybrid_evaluation import _percentiles
from .jobs.contracts import JobIds
from .jobs.repository import JobRepository
from .rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from .rag.field_queries import field_queries
from .rag.hybrid import HybridPolicy, HybridRetriever, rank_pool
from .rag.reranking import LocalCrossEncoder, RerankingConfig, reranking_query, rerank_prefix
from .rag.retrieval import LocalRetriever
from .rag.store import PassageIndex

DEPTHS = (20, 50, 100)
BUDGETS = (.25, 1., 5.)
DIAGNOSTICS = {
    "adaptive-holdout-v1.json": ("holdout", "89f431900977f9715674653eb1ff50571b2fb9720aeefab020268eaf74bd6545"),
    "early-exit-adaptive-v1.json": ("pilot", "553440c942b136080763fbcf9eea81350bdf1ede6a85581b0203b615c3ce8e5e"),
}


def _verify_lock(lock_path):
    lock = json.loads(lock_path.read_bytes())
    for path, digest in lock["code_sha256_lf"].items():
        if sha256(Path(path).read_text(encoding="utf-8").encode()).hexdigest() != digest:
            raise ValueError(f"locked retrieval implementation differs: {path}")
    return lock


def _score_prefixes(scorer, query, ids, passages, depths, batch_size, deadline):
    """Reuse completed scores at nested cutoffs and time the exact batch boundary."""
    arms = {}
    started = perf_counter()
    scores, lengths, checkpoints = [], [], []
    reason = None
    for depth in depths:
        target = min(depth, len(ids))
        for position in range(len(scores), target, batch_size):
            batch = ids[position:min(position + batch_size, target)]
            result = scorer.score_batch(query, tuple(passages[pid].quote for pid in batch), deadline)
            checkpoints.append((perf_counter() - started, len(scores)))
            lengths.extend(result.token_lengths)
            if result.reason:
                reason = result.reason
                break
            scores.extend(result.values)
        arms[depth] = {
            "ids": rerank_prefix(ids, tuple(scores)) if reason is None else ids,
            "latency_ms": (perf_counter() - started) * 1000,
            "scored": len(scores),
            "max_pair_tokens": max(lengths, default=0),
            "reason": reason,
            "checkpoints": tuple(checkpoints),
        }
        if reason:
            for remaining in depths[depths.index(depth) + 1:]:
                arms[remaining] = arms[depth]
            break
    return arms


def _first(order, gold):
    return next((i for i, pid in enumerate(order[:10], 1) if pid in gold), None)


def _stats(rows, arm):
    ranks = [row["arms"][arm]["first_rank"] for row in rows]
    baseline = [row["arms"]["baseline"]["first_rank"] for row in rows]
    return {
        "labels": len(ranks),
        "hits_at_5": sum(rank is not None and rank <= 5 for rank in ranks),
        "hits_at_10": sum(rank is not None for rank in ranks),
        "mrr_at_10": mean(0 if rank is None else 1 / rank for rank in ranks),
        "gained_at_10": sum(old is None and new is not None for old, new in zip(baseline, ranks, strict=True)),
        "lost_at_10": sum(old is not None and new is None for old, new in zip(baseline, ranks, strict=True)),
        "fallbacks": dict(Counter(row["arms"][arm]["reason"] for row in rows if row["arms"][arm]["reason"])),
        "extra_latency_ms": _percentiles([row["arms"][arm]["latency_ms"] for row in rows]),
        "total_latency_ms": _percentiles([row["candidate_ms"] + row["arms"][arm]["latency_ms"] for row in rows]),
    }


def evaluate(jobs, vectors, dataset, lock, old_report, config, *, baseline_only=False, focus_titles=False):
    try:
        import psutil
    except ImportError:
        process = None
    else:
        process = psutil.Process()
    peak_rss = 0
    started, cpu = perf_counter(), process_time()
    embedding = LocalSentenceEncoder(dataset["embedding_model"], dataset["embedding_revision"])
    embedding.encode_passages(["Offline embedding warm-up."])
    scorer = None if baseline_only else LocalCrossEncoder(config)
    warmup = None
    if scorer:
        clock = perf_counter()
        smoke = scorer.score_batch("Which planet is called the red planet?",
                                   ("Mars is the red planet.", "Venus has a thick atmosphere."),
                                   monotonic() + config.seconds)
        if smoke.reason or len(smoke.values) != 2 or smoke.values[0] <= smoke.values[1]:
            raise RuntimeError(f"pinned cross-encoder smoke test failed: {smoke.reason}")
        warmup = {"ms": (perf_counter() - clock) * 1000, "scores": smoke.values,
                  "max_input_tokens": scorer._load().max_seq_length}
    baseline = HybridPolicy.model_validate(lock["hybrid_policy"])
    chunking = ChunkConfig.model_validate(lock["chunk_config"])
    old_ranks = {row["id"]: row["ranks"]["selected"] for row in old_report["per_query"]}
    rows, batch_probes = [], []
    sampled_fields = set()
    for entry in dataset["papers"]:
        ids = JobIds.model_validate(entry["scope"])
        repo = AcquisitionRepository(jobs, ids)
        source = repo.get(entry["study_id"])
        if source is None or (source.sha256, source.acquired_version_id) != (entry["pdf_sha256"], entry["version_id"]):
            raise ValueError("diagnostic paper identity mismatch")
        index = PassageIndex.persistent(repo, chunking, embedding, vectors)
        retriever = HybridRetriever(LocalRetriever(index), baseline)
        status = index.status(source.document.id)
        if status is None or not retriever.lexical.prepare(status, monotonic() + baseline.seconds):
            raise ValueError("existing lexical and dense diagnostic indexes are required")
        paper = PaperScope(study_id=source.study_id, version_id=source.acquired_version_id,
                           document_id=source.document.id)
        for label in entry["queries"]:
            query = RetrievalQuery(**ids.model_dump(), paper=paper, query="field evidence", top_k=10)
            field = label["field"]
            if focus_titles and field not in {"metrics", "limitations"}:
                continue
            clock = perf_counter()
            pool = retriever.candidates(query, source, field, title=entry["title"])
            candidates = tuple(pid for pid, _ in rank_pool(pool, baseline, DEPTHS[-1]))
            candidate_ms = (perf_counter() - clock) * 1000
            if pool.diagnostics:
                raise RuntimeError(f"baseline candidate generation degraded: {pool.diagnostics}")
            gold = {p.id for p in pool.passages.values() if _matches(source, p, label)}
            base_rank = _first(candidates, gold)
            if base_rank != old_ranks[label["id"]]:
                raise ValueError(f"baseline rank differs from locked result: {label['id']}")
            arms = {"baseline": {"first_rank": base_rank, "latency_ms": 0, "reason": None,
                                 "top_passage_id": candidates[0] if candidates else None}}
            if focus_titles:
                queries = {
                    "field_and_title": reranking_query(source, field, entry["title"]),
                    "field_only": field_queries(source, field)[0],
                }
                for arm, text in queries.items():
                    trial = _score_prefixes(scorer, text, candidates, pool.passages, (20,), config.batch_size,
                                            monotonic() + config.seconds)[20]
                    arms[arm] = {"first_rank": _first(trial["ids"], gold), "latency_ms": trial["latency_ms"],
                                 "reason": trial["reason"], "top_passage_id": trial["ids"][0]
                                 if trial["ids"] else None, "max_pair_tokens": trial["max_pair_tokens"]}
            elif scorer:
                text = reranking_query(source, field, entry["title"])
                measured = _score_prefixes(scorer, text, candidates, pool.passages, DEPTHS, config.batch_size,
                                           monotonic() + config.seconds)
                for depth, result in measured.items():
                    for budget in BUDGETS:
                        reason = result["reason"]
                        overrun = next(((1000 * elapsed, done) for elapsed, done in result["checkpoints"]
                                        if elapsed > budget), None)
                        if overrun is not None:
                            reason = "rerank_time_limit"
                        order = candidates if reason else result["ids"]
                        arms[f"k{depth}_budget{budget:g}"] = {
                            "first_rank": _first(order, gold),
                            "latency_ms": overrun[0] if overrun is not None else result["latency_ms"],
                            "reason": reason, "scored": overrun[1] if overrun is not None else result["scored"],
                            "max_pair_tokens": result["max_pair_tokens"],
                            "top_passage_id": order[0] if order else None,
                        }
                if field not in sampled_fields:
                    sampled_fields.add(field)
                    samples = {}
                    for batch in (4, 8, 16):
                        trial = _score_prefixes(scorer, text, candidates, pool.passages, (50,), batch,
                                                monotonic() + config.seconds)[50]
                        samples[str(batch)] = {"latency_ms": trial["latency_ms"], "reason": trial["reason"],
                                               "first_rank": _first(trial["ids"], gold)}
                    batch_probes.append({"id": label["id"], "batch_sizes": samples})
            if process:
                peak_rss = max(peak_rss, process.memory_info().rss)
            rows.append({"id": label["id"], "field": field, "version_id": source.acquired_version_id,
                         "available": _available(source, label), "indexed": bool(gold),
                         "pool_coverage": {str(depth): bool(gold.intersection(candidates[:depth])) for depth in DEPTHS},
                         "candidate_ms": candidate_ms, "arms": arms})
        print(source.acquired_version_id, "completed", flush=True)
    arm_names = rows[0]["arms"]
    fields = {row["field"] for row in rows}
    mode = "baseline_only" if baseline_only else "field_query_focus" if focus_titles else "reranking"
    return {"baseline_revision": lock["policy_revision"], "mode": mode,
            "reranking_config": config.model_dump() if scorer else None, "warmup": warmup,
            "coverage": {str(depth): sum(row["pool_coverage"][str(depth)] for row in rows) for depth in DEPTHS},
            "arms": {arm: _stats(rows, arm) for arm in arm_names},
            "fields": {field: {arm: _stats([row for row in rows if row["field"] == field], arm)
                               for arm in arm_names} for field in sorted(fields)},
            "batch_probes": batch_probes, "sampled_peak_rss": peak_rss or None,
            "peak_process_ram": getattr(process.memory_info(), "peak_wset", None) if process else None,
            "wall_seconds": perf_counter() - started, "cpu_seconds": process_time() - cpu, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--vectors", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--baseline-only", action="store_true")
    modes.add_argument("--focus-titles", action="store_true", help="compare titles on metrics and limitations only")
    args = parser.parse_args()
    if args.dataset.name not in DIAGNOSTICS or not args.database.is_file() or args.output.exists():
        parser.error("supply a known diagnostic dataset, indexed database and a new output path")
    group, expected = DIAGNOSTICS[args.dataset.name]
    raw = args.dataset.read_bytes()
    if sha256(raw).hexdigest() != expected:
        parser.error("diagnostic dataset digest mismatch")
    lock = _verify_lock(Path("evaluation/datasets/hybrid-retrieval-policy-v1-lock.json"))
    old_path = Path(f"evaluation/results/hybrid-retrieval-{group}.json")
    if sha256(old_path.read_bytes()).hexdigest() != lock["diagnostic_reports_sha256"][old_path.as_posix()]:
        parser.error("locked baseline report digest mismatch")
    import torch

    torch.set_num_threads(4)
    config = (RerankingConfig(pool_size=20, batch_size=4, seconds=5) if args.focus_titles
              else RerankingConfig(pool_size=100, seconds=20))
    with patch("socket.socket.connect", _deny), patch("socket.socket.connect_ex", _deny):
        result = evaluate(JobRepository(args.database), args.vectors, json.loads(raw), lock,
                          json.loads(old_path.read_bytes()), config,
                          baseline_only=args.baseline_only, focus_titles=args.focus_titles)
    result["dataset_sha256"] = expected
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


if __name__ == "__main__":
    main()

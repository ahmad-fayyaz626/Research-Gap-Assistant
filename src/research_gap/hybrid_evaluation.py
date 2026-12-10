"""Run reproducible hybrid retrieval ablations on the two inspected datasets."""

import argparse
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean, median
from time import monotonic, perf_counter, process_time
from unittest.mock import patch

from .acquisition.repository import AcquisitionRepository
from .adaptive_evaluation import _available, _deny, _matches
from .embeddings import LocalSentenceEncoder
from .jobs.contracts import JobIds
from .jobs.repository import JobRepository
from .rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from .rag.hybrid import POLICY_REVISION, CandidatePool, HybridPolicy, HybridRetriever, rank_pool
from .rag.retrieval import LocalRetriever
from .rag.store import PassageIndex
from .understanding.engine import FIELD_QUERIES

ARMS = {
    "dense": (1, 0, 0), "lexical": (0, 1, 0), "section": (0, 0, 1),
    "equal_rrf": (1, 1, 0), "lexical_weighted_rrf": (1, 2, 0), "dense_weighted_rrf": (2, 1, 0),
    "rrf_with_section": (1, 1, .25),
}


def _metrics(rows, arm):
    ranks = [row["ranks"][arm] for row in rows]
    return {"recall_at_5": mean(rank is not None and rank <= 5 for rank in ranks),
            "recall_at_10": mean(rank is not None for rank in ranks),
            "mrr_at_10": mean(1 / rank if rank is not None else 0 for rank in ranks)}


def _coverage(rows):
    keys = rows[0]["coverage"]
    return {key: mean(row["coverage"][key] for row in rows) for key in keys}


def _metrics_for_fields(rows):
    fields = defaultdict(list)
    for row in rows:
        fields[row["field"]].append(row)
    return {field: {"labels": len(group), "available": sum(row["available"] for row in group),
                    "indexed": sum(row["indexed"] for row in group), "coverage": _coverage(group),
                    "ranking": {arm: _metrics(group, arm) for arm in group[0]["ranks"]}}
            for field, group in fields.items()}


def _percentiles(samples):
    ordered = sorted(samples)
    return {"p50": median(ordered), "p95": ordered[(95 * len(ordered) + 99) // 100 - 1]}


def evaluate(jobs: JobRepository, vectors: Path, dataset: dict, encoder: LocalSentenceEncoder) -> dict:
    try:
        import psutil
    except ImportError:
        process = None
    else:
        process = psutil.Process()

    policies = {name: HybridPolicy(ranking="fusion", dense_weight=dense,
                                  lexical_weight=lexical, section_weight=section)
                for name, (dense, lexical, section) in ARMS.items()}
    policies["lexical_first"] = HybridPolicy()
    candidates_policy = HybridPolicy(depth=100, instructed=False)
    configuration = ChunkConfig(embedding_identity=encoder.identity)
    rows, papers = [], []
    lexical_seconds, lexical_cpu = 0., 0.
    clock, cpu = perf_counter(), process_time()
    rss = [process.memory_info().rss] if process else []
    with jobs.connect() as db:
        before = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    for paper in dataset["papers"]:
        ids = JobIds.model_validate(paper["scope"])
        repository = AcquisitionRepository(jobs, ids)
        source = repository.get(paper["study_id"])
        if source is None or (source.sha256, source.acquired_version_id) != (paper["pdf_sha256"], paper["version_id"]):
            raise ValueError("diagnostic PDF identity mismatch")
        index = PassageIndex.persistent(repository, configuration, encoder, vectors)
        status = index.status(source.document.id)
        if status is None or status.status != "indexed":
            raise ValueError("evaluation requires a ready diagnostic index")
        legacy = LocalRetriever(index)
        retriever = HybridRetriever(legacy, candidates_policy)
        selected = HybridRetriever(legacy, HybridPolicy())
        with_bibliography = HybridRetriever(legacy, HybridPolicy(depth=100, instructed=False,
                                                               exclude_bibliography=False))
        started, cpu_started = perf_counter(), process_time()
        if not retriever.lexical.prepare(status, monotonic() + candidates_policy.seconds):
            raise RuntimeError("cannot prepare diagnostic lexical index")
        lexical_seconds += perf_counter() - started
        lexical_cpu += process_time() - cpu_started
        scope = PaperScope(study_id=source.study_id, version_id=source.acquired_version_id,
                           document_id=source.document.id)
        stored = index.passages(source.document.id)
        for label in paper["queries"]:
            research_field = label["field"]
            query = RetrievalQuery(**ids.model_dump(), paper=scope, query=FIELD_QUERIES[research_field], top_k=10)
            # The paper's public title is frozen ingestion metadata. The only label input to
            # candidate generation is the field name, exactly as in the worker.
            pool = retriever.candidates(query, source, research_field, title=paper["title"], section=True)
            started = perf_counter()
            prefix = selected.candidates(query, source, research_field, title=paper["title"])
            production_ranking = rank_pool(prefix, policies["lexical_first"], 10)
            elapsed = (perf_counter() - started) * 1000
            if process:
                rss.append(process.memory_info().rss)
            bibliography = with_bibliography.candidates(query, source, research_field, title=paper["title"], section=True)
            dense_baseline = legacy.retrieve(query)
            specific = legacy.retrieve(query.model_copy(update={"query": label["query"]}))
            gold = {p.id for p in stored if _matches(source, p, label)}
            selected_twenty = {pid for pid, _ in rank_pool(prefix, policies["lexical_first"], 20)}
            dense = {pid for arm in pool.dense for pid in arm}
            lexical = {pid for arm in pool.lexical for pid in arm}
            section = set(pool.section)
            shallow = {pid for arm in (*pool.dense, *pool.lexical) for pid in arm[:50]}

            def first(pids):
                return next((rank for rank, pid in enumerate(pids, 1) if pid in gold), None)

            shallow_pool = CandidatePool(passages=pool.passages, dense=tuple(r[:50] for r in pool.dense),
                                         lexical=tuple(r[:50] for r in pool.lexical), section=pool.section[:50])
            ranks = {arm: first(pid for pid, _ in rank_pool(pool, policy, 10)) for arm, policy in policies.items()}
            ranks.update({"selected": first(pid for pid, _ in production_ranking),
                          "lexical_weighted_depth50": first(pid for pid, _ in rank_pool(
                              shallow_pool, policies["lexical_weighted_rrf"], 10)),
                          "prefix_equal_rrf": first(pid for pid, _ in rank_pool(prefix, policies["equal_rrf"], 10)),
                          "bibliography_included_rrf": first(pid for pid, _ in rank_pool(
                              bibliography, policies["lexical_weighted_rrf"], 10)),
                          "old_worker_dense": first(hit.passage.id for hit in dense_baseline.hits),
                          "specific_question_dense_reference": first(hit.passage.id for hit in specific.hits)})
            rows.append({"id": label["id"], "field": research_field, "version_id": source.acquired_version_id,
                         "available": _available(source, label), "indexed": bool(gold), "ranks": ranks,
                         "coverage": {"dense": bool(gold & dense), "lexical": bool(gold & lexical),
                                      "section": bool(gold & section), "dense_lexical_depth50": bool(gold & shallow),
                                      "dense_lexical_depth100": bool(gold & (dense | lexical)),
                                      "union_with_sections": bool(gold & pool.ids),
                                      "prefix_union": bool(gold & prefix.ids),
                                      "selected_top20": bool(gold & selected_twenty),
                                      "union_with_bibliography": bool(gold & bibliography.ids)},
                         "unique_candidates": len(prefix.ids), "latency_ms": elapsed,
                         "gold_bibliography_candidates": len(gold & retriever.bibliography_ids()),
                         "first_candidate_id": production_ranking[0][0] if production_ranking else None,
                         "diagnostics": list(prefix.diagnostics)})
        bibliography_ids = retriever.bibliography_ids()
        papers.append({"version_id": source.acquired_version_id, "passages": len(stored),
                       "bibliography_passages": len(bibliography_ids)})
        print(source.acquired_version_id, len(stored), len(bibliography_ids), flush=True)
    with jobs.connect() as db:
        after = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    indexed_rows = [row for row in rows if row["indexed"]]
    return {"revision": POLICY_REVISION, "embedding": encoder.identity, "queries": len(rows),
            "available": sum(row["available"] for row in rows), "indexed": len(indexed_rows),
            "coverage": _coverage(rows), "coverage_conditional_on_indexed": _coverage(indexed_rows),
            "ranking": {arm: _metrics(rows, arm) for arm in rows[0]["ranks"]},
            "field_metrics": _metrics_for_fields(rows),
            "latency_ms": _percentiles([row["latency_ms"] for row in rows]),
            "unique_candidates": _percentiles([row["unique_candidates"] for row in rows]),
            "lexical_build_wall_seconds": lexical_seconds, "lexical_build_cpu_seconds": lexical_cpu,
            "sqlite_bytes_added": after - before, "total_evaluation_wall_seconds": perf_counter() - clock,
            "total_evaluation_cpu_seconds": process_time() - cpu, "sampled_peak_rss_bytes": max(rss, default=None),
            "process_peak_working_set_bytes": getattr(process.memory_info(), "peak_wset", None) if process else None,
            "gold_bibliography_candidates": sum(row["gold_bibliography_candidates"] for row in rows),
            "papers": papers, "per_query": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True, help="a disposable copy with committed passages")
    parser.add_argument("--vectors", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    allowed = {
        "adaptive-holdout-v1.json": "89f431900977f9715674653eb1ff50571b2fb9720aeefab020268eaf74bd6545",
        "early-exit-adaptive-v1.json": "553440c942b136080763fbcf9eea81350bdf1ede6a85581b0203b615c3ce8e5e",
    }
    if args.dataset.name not in allowed or not args.database.is_file() or args.output.exists():
        parser.error("supply an inspected dataset, disposable indexed database, and a new output path")
    import torch

    torch.set_num_threads(4)
    raw = args.dataset.read_bytes()
    if sha256(raw).hexdigest() != allowed[args.dataset.name]:
        parser.error("diagnostic dataset hash mismatch")
    dataset = json.loads(raw)
    encoder = LocalSentenceEncoder(dataset["embedding_model"], dataset["embedding_revision"])
    with patch("socket.socket.connect", _deny), patch("socket.socket.connect_ex", _deny):
        encoder.encode_passages(["Offline diagnostic warm-up"])
        result = evaluate(JobRepository(args.database), args.vectors, dataset, encoder)
    result["dataset_sha256"] = sha256(raw).hexdigest()
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()

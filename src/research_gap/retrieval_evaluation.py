"""Score a frozen, paper-scoped retrieval pilot against reviewed source spans."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import mean, median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from pydantic import Field

from .acquisition.repository import AcquisitionRepository
from .contracts import Contract, Text
from .embeddings import LocalSentenceEncoder
from .jobs.contracts import JobIds
from .jobs.repository import JobRepository
from .rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from .rag.retrieval import LocalRetriever
from .rag.store import PassageIndex
from .understanding.contracts import FIELDS, ResearchField


class GoldSpan(Contract):
    page: int = Field(ge=1)
    locator: Text
    pdf_anchor_box: tuple[float, float, float, float] | None = None
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, gt=0)
    text_sha256: str | None = None


class LabeledQuery(Contract):
    id: Text
    field: ResearchField
    text: Text
    evidence: tuple[GoldSpan, ...] = Field(min_length=1)


class ReviewedPaper(Contract):
    scope: JobIds
    study_id: Text
    title: Text
    version_id: Text
    source_url: Text
    pdf_sha256: Text
    discovery_rank: int
    queries: tuple[LabeledQuery, ...]


class Pilot(Contract):
    id: Text
    reviewer: Text
    selection: Text
    embedding_model: Text
    embedding_revision: Text
    papers: tuple[ReviewedPaper, ...] = Field(min_length=1)


def _contains(passage, gold):
    return (gold.start is not None and passage.page == gold.page
            and passage.start <= gold.start < gold.end <= passage.end)


def evidence_ranks(hits, evidence):
    """Record each expected span's first containing passage and count repeated matches."""
    first_ranks = [None] * len(evidence)
    duplicate_matches = 0
    for hit in hits:
        passage = hit.passage
        for position, gold in enumerate(evidence):
            if _contains(passage, gold):
                if first_ranks[position] is None:
                    first_ranks[position] = hit.rank
                else:
                    duplicate_matches += 1
    return first_ranks, duplicate_matches


def _verify_gold(document, gold: GoldSpan) -> None:
    if gold.start is None:
        if gold.end is not None or gold.text_sha256 is not None or document.parsing == "parsed":
            raise ValueError("offset-free labels require unavailable parsed page text")
        return
    if (gold.end is None or not gold.text_sha256 or gold.page > len(document.pages)
            or not 0 <= gold.start < gold.end <= len(document.pages[gold.page - 1])):
        raise ValueError("gold span lies outside the canonical page")
    source = document.pages[gold.page - 1][gold.start:gold.end]
    if sha256(source.encode("utf-8")).hexdigest() != gold.text_sha256:
        raise ValueError("gold span hash differs from the frozen label")


def _run_paper(paper, db, vector_path, config, encoder):
    repo = AcquisitionRepository(db, paper.scope)
    source = repo.get(paper.study_id)
    if not source or source.acquired_version_id != paper.version_id or source.sha256 != paper.pdf_sha256:
        raise ValueError(f"frozen source differs for {paper.study_id}")
    queries = paper.queries
    if len(queries) != len(FIELDS) or {query.field for query in queries} != set(FIELDS):
        raise ValueError("each pilot paper requires one query per research field")
    for query in queries:
        for gold in query.evidence:
            _verify_gold(source.document, gold)
    index = PassageIndex.persistent(repo, config, encoder, vector_path)
    started = perf_counter()
    status = index.index(source)
    index_ms = (perf_counter() - started) * 1_000
    passages = index.passages(source.document.id)
    retriever = LocalRetriever(index)
    scope = PaperScope(study_id=source.study_id, document_id=source.document.id, version_id=paper.version_id)
    results = []
    for query in queries:
        request = RetrievalQuery(**paper.scope.model_dump(), paper=scope, query=query.text, top_k=10)
        started = perf_counter()
        result = retriever.retrieve(request)
        elapsed = (perf_counter() - started) * 1_000
        if any(hit.version_id != paper.version_id or hit.passage.document_id != source.document.id for hit in result.hits):
            raise ValueError("retrieval returned evidence outside the frozen paper version")
        ranks, duplicates = evidence_ranks(result.hits, query.evidence)
        matches = [rank for rank in ranks if rank is not None]
        results.append({
            "id": query.id, "field": query.field, "query": query.text, "latency_ms": elapsed,
            "retrieval_status": result.status, "retrieval_reason": result.reason,
            "gold_ranks": ranks, "duplicate_gold_matches": duplicates,
            "gold_in_index": [any(_contains(passage, gold) for passage in passages) for gold in query.evidence],
            "recall_at_5": sum(rank <= 5 for rank in matches) / len(ranks),
            "recall_at_10": len(matches) / len(ranks),
            "reciprocal_rank_at_10": 1 / min(matches) if matches else 0,
            "hits": [{"rank": hit.rank, "similarity": hit.score, "passage_id": hit.passage.id,
                      "page": hit.passage.page, "start": hit.passage.start, "end": hit.passage.end} for hit in result.hits],
        })
    return {"title": paper.title, "study_id": paper.study_id, "document_id": source.document.id,
            "version_id": paper.version_id, "source_url": paper.source_url, "pdf_sha256": paper.pdf_sha256,
            "availability": source.document.availability, "parsing": source.document.parsing,
            "source_reason": source.failure_reason, "failed_page": source.failed_page,
            "indexing_ms": index_ms, "index_status": status.status, "index_reason": status.reason,
            "passage_count": status.passage_count, "queries": results}


def summarize(rows):
    latencies = sorted(row["latency_ms"] for row in rows)
    return {"queries": len(rows), "recall_at_5": mean(row["recall_at_5"] for row in rows),
            "recall_at_10": mean(row["recall_at_10"] for row in rows),
            "mrr_at_10": mean(row["reciprocal_rank_at_10"] for row in rows),
            "query_mean_ms": mean(latencies), "query_median_ms": median(latencies),
            "query_p95_ms": latencies[ceil(len(latencies) * .95) - 1],
            "duplicate_gold_matches": sum(row["duplicate_gold_matches"] for row in rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpu-threads", type=int, default=4)
    args = parser.parse_args()
    if not args.database.is_file() or args.output.exists() or args.cpu_threads < 1:
        parser.error("supply an existing frozen database, a new output file, and a positive CPU thread count")
    data = args.dataset.read_bytes()
    pilot = Pilot.model_validate_json(data)
    query_ids = [query.id for paper in pilot.papers for query in paper.queries]
    if len(set(query_ids)) != len(query_ids):
        parser.error("query identifiers must be unique")

    import chromadb
    import sentence_transformers
    import torch

    def outbound_connection(*_args, **_kwargs):
        raise RuntimeError("network use is disabled during frozen retrieval evaluation")

    torch.set_num_threads(args.cpu_threads)
    encoder = LocalSentenceEncoder(pilot.embedding_model, pilot.embedding_revision)
    config = ChunkConfig(embedding_identity=encoder.identity)
    with TemporaryDirectory(prefix="retrieval-work-", ignore_cleanup_errors=True) as root:
        workspace = Path(root)
        db = JobRepository(workspace / "copies.sqlite")
        with JobRepository(args.database).connect() as source, db.connect() as copy:
            source.backup(copy)
        with ExitStack() as guards:
            guards.enter_context(patch("socket.socket.connect", outbound_connection))
            guards.enter_context(patch("socket.socket.connect_ex", outbound_connection))
            started = perf_counter()
            encoder.encode_passages(["Retrieval evaluation warm-up on CPU."])
            warmup_ms = (perf_counter() - started) * 1_000
            papers = [_run_paper(paper, db, workspace / "chroma", config, encoder) for paper in pilot.papers]
    rows = [row for paper in papers for row in paper["queries"]]
    output = {"dataset_id": pilot.id, "dataset_sha256": sha256(data).hexdigest(),
              "database_sha256": sha256(args.database.read_bytes()).hexdigest(),
              "utc_timestamp": datetime.now(timezone.utc).isoformat(),
              "git_base_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
              "config": config.model_dump(), "config_key": config.key, "cpu_threads": args.cpu_threads,
              "versions": {"torch": torch.__version__, "sentence_transformers": sentence_transformers.__version__,
                           "chromadb": chromadb.__version__}, "model_warmup_ms": warmup_ms,
              "total_indexing_ms": sum(paper["indexing_ms"] for paper in papers),
              "summary": summarize(rows), "by_field": {field: summarize([row for row in rows if row["field"] == field])
                                                     for field in FIELDS}, "papers": papers}
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)
        file.write("\n")
    print(json.dumps(output["summary"], indent=2))


if __name__ == "__main__":
    main()

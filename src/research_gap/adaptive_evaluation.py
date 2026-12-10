"""Compare accepted evidence and retrieval against parser-independent PDF anchors."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter
from unicodedata import normalize
from unittest.mock import patch

from .acquisition.repository import AcquisitionRepository
from .embeddings import LocalSentenceEncoder
from .jobs.contracts import JobIds
from .jobs.repository import JobRepository
from .rag.contracts import ChunkConfig, PaperScope, RetrievalQuery
from .rag.contracts import RetrievedPassage
from .rag.retrieval import LocalRetriever
from .rag.store import PassageIndex
from .understanding.evidence import resolve_hit


def evidence_tokens(text):
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", normalize("NFKC", text))
    return re.findall(r"\w+|[^\w\s]", text.casefold())


def token_digest(tokens):
    return sha256(" ".join(tokens).encode()).hexdigest()


def _intersects(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _contains(text, label):
    tokens = evidence_tokens(text)
    size = label["tokens"]
    return any(token_digest(tokens[i:i + size]) == label["text_sha256"] for i in range(len(tokens) - size + 1))


def _matches(outcome, passage, label):
    if passage.page != label["page"] or not _contains(passage.quote, label):
        return False
    if not outcome.representation:
        return True  # Historical citations address the entire immutable physical page.
    region = next((item for item in outcome.representation.pages[passage.page - 1].regions
                   if item.id == passage.region_id), None)
    return bool(region and any(_intersects(line.box, label["box"]) and line.start < passage.end
                               and line.end > passage.start for line in region.lines))


def _available(outcome, label):
    page = label["page"]
    if outcome.representation:
        return page <= len(outcome.representation.pages) and any(
            _contains(region.text, label) and any(_intersects(line.box, label["box"]) for line in region.lines)
            for region in outcome.representation.pages[page - 1].regions
        )
    return page <= len(outcome.document.pages) and _contains(outcome.document.pages[page - 1], label)


def _deny(*_args, **_kwargs):
    raise RuntimeError("network access is prohibited during frozen evaluation")


def evaluate(jobs, dataset, directory, encoder):
    config = ChunkConfig(embedding_identity=encoder.identity)
    rows, papers = [], []
    checked_citations = wrong_citations = gap_crossings = duplicate_lines = 0
    for entry in dataset["papers"]:
        ids = JobIds.model_validate(entry["scope"])
        repo = AcquisitionRepository(jobs, ids)
        outcome = repo.get(entry["study_id"])
        if outcome is None or outcome.sha256 != entry["pdf_sha256"] or outcome.acquired_version_id != entry["version_id"]:
            raise ValueError("frozen PDF identity mismatch")
        if outcome.representation:
            for page in outcome.representation.pages:
                boxes = [line.box for region in page.regions for line in region.lines]
                duplicate_lines += len(boxes) - len(set(boxes))
        index = PassageIndex.persistent(repo, config, encoder, directory)
        started = perf_counter()
        status = index.index(outcome)
        index_ms = (perf_counter() - started) * 1_000
        stored = index.passages(outcome.document.id)
        for passage in stored:
            checked_citations += 1
            hit = RetrievedPassage(passage=passage, version_id=outcome.acquired_version_id, rank=1, score=0)
            if not resolve_hit(outcome, hit, index.passage(outcome.document.id, passage.id)):
                wrong_citations += 1
        retriever = LocalRetriever(index)
        scope = PaperScope(study_id=outcome.study_id, version_id=outcome.acquired_version_id,
                           document_id=outcome.document.id)
        for label in entry["queries"]:
            started = perf_counter()
            hits = retriever.retrieve(RetrievalQuery(**ids.model_dump(), paper=scope,
                                                     query=label["query"], top_k=10)).hits
            elapsed = (perf_counter() - started) * 1_000
            ranks = []
            for hit in hits:
                checked_citations += 1
                if not resolve_hit(outcome, hit, index.passage(hit.passage.document_id, hit.passage.id)):
                    wrong_citations += 1
                    continue
                if _matches(outcome, hit.passage, label):
                    ranks.append(hit.rank)
            rows.append({"id": label["id"], "field": label["field"],
                         "evidence_available": bool(_available(outcome, label)),
                         "evidence_indexed": any(_matches(outcome, passage, label) for passage in stored),
                         "first_rank": min(ranks, default=None), "query_ms": elapsed})
        if outcome.representation and outcome.representation.has_text:
            accepted = {(page.number, region.id): len(region.text)
                        for page in outcome.representation.pages for region in page.regions}
            gap_crossings += sum((passage.page, passage.region_id) not in accepted
                                 or passage.end > accepted[(passage.page, passage.region_id)] for passage in stored)
        with jobs.connect() as connection:
            attempts = connection.execute("""SELECT elapsed_seconds, result FROM parser_attempts
                     WHERE session_id=? AND job_id=? AND study_id=? AND status='settled'""",
                                          (*repo.scope, outcome.study_id)).fetchall()
        usage = [json.loads(item[1]) for item in attempts]
        papers.append({"study_id": outcome.study_id, "parsing": outcome.document.parsing,
                       "index_status": status.status, "index_ms": index_ms, "passages": status.passage_count,
                       "parser_wall_seconds": sum(row[0] for row in attempts),
                       "parser_cpu_seconds": sum(item.get("cpu_seconds", 0) for item in usage),
                       "peak_parser_working_set_bytes": max((item.get("peak_working_set_bytes") or 0 for item in usage),
                                                            default=0) or None})
    ranks = [row["first_rank"] or 11 for row in rows]
    return {"queries": len(rows), "evidence_availability": mean(row["evidence_available"] for row in rows),
            "recall_at_5": mean(rank <= 5 for rank in ranks), "recall_at_10": mean(rank <= 10 for rank in ranks),
            "mrr_at_10": mean(1 / rank if rank <= 10 else 0 for rank in ranks),
            "citation_checks": checked_citations, "citation_failures": wrong_citations,
            "chunks_crossing_quarantine": gap_crossings, "duplicate_source_lines": duplicate_lines,
            "median_query_ms": median(row["query_ms"] for row in rows),
            "papers": papers, "per_query": rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dataset", type=Path, required=True)
    cli.add_argument("--database", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    import torch

    torch.set_num_threads(4)
    raw = args.dataset.read_bytes()
    dataset = json.loads(raw)
    if not args.database.is_file() or args.output.exists():
        cli.error("supply an existing corpus database and a new output path")
    encoder = LocalSentenceEncoder(dataset["embedding_model"], dataset["embedding_revision"])
    with TemporaryDirectory(ignore_cleanup_errors=True) as work, patch("socket.socket.connect", _deny), patch(
            "socket.socket.connect_ex", _deny):
        root = Path(work)
        copy = JobRepository(root / "corpus.sqlite")
        with JobRepository(args.database).connect() as source, copy.connect() as destination:
            source.backup(destination)
        encoder.encode_passages(["Offline evaluation warm-up."])
        result = evaluate(copy, dataset, root / "vectors", encoder)
    result["dataset_sha256"] = sha256(raw).hexdigest()
    result["corpus_sha256"] = sha256(args.database.read_bytes()).hexdigest()
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, ensure_ascii=False)
        file.write("\n")
    print(json.dumps({key: value for key, value in result.items() if key not in {"papers", "per_query"}}, indent=2))


if __name__ == "__main__":
    main()

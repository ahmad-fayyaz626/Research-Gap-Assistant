"""Run Engine 2 against a completed discovery job with labeled mock responses."""

import argparse
from pathlib import Path

from ..acquisition.contracts import AcquisitionConfig
from ..acquisition.fetcher import PdfFetcher
from ..acquisition.repository import AcquisitionRepository
from ..acquisition.service import AcquisitionService
from ..embeddings import LocalSentenceEncoder
from ..jobs.contracts import JobIds
from ..jobs.repository import JobRepository
from ..jobs.worker import WorkerBusy
from ..rag.contracts import ChunkConfig
from .contracts import AnalysisLimits
from .model import FixtureModel, FixtureSupport, OfflineFixture
from .workflow import run_understanding


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--storage", type=Path, required=True)
    parser.add_argument("--vector-path", type=Path, required=True)
    parser.add_argument("--model-fixture", type=Path, required=True)
    parser.add_argument("--embedding-model", required=True)
    parser.add_argument("--embedding-revision", required=True)
    parser.add_argument("--max-passage-tokens", type=int, default=ChunkConfig.model_fields["max_tokens"].default)
    parser.add_argument("--passage-overlap-tokens", type=int, default=ChunkConfig.model_fields["overlap_tokens"].default)
    parser.add_argument("--acquisition-seconds", type=float, required=True)
    parser.add_argument("--processing-seconds", type=float, default=45)
    parser.add_argument("--fallback-pages", type=int, default=8)
    parser.add_argument("--analysis-seconds", type=float, required=True)
    parser.add_argument("--model-calls", type=int, required=True)
    parser.add_argument("--token-budget", type=int, required=True)
    parser.add_argument("--tokens-per-call", type=int, required=True)
    args = parser.parse_args()
    jobs = JobRepository(args.database)
    jobs.initialize()
    ids = JobIds(session_id=args.session_id, job_id=args.job_id)
    job = jobs.view(ids)
    if job is None or job.status != "completed" or job.discovery is None:
        parser.error("the job must have a completed discovery result in the supplied session")
    try:
        fixture = OfflineFixture.model_validate_json(args.model_fixture.read_bytes())
        config = AcquisitionConfig(storage_root=args.storage, processing_seconds=args.processing_seconds,
                                   fallback_pages=args.fallback_pages)
        embedder = LocalSentenceEncoder(args.embedding_model, args.embedding_revision)
        chunks = ChunkConfig(embedding_identity=embedder.identity, max_tokens=args.max_passage_tokens,
                             overlap_tokens=args.passage_overlap_tokens)
        limits = AnalysisLimits(model_calls=args.model_calls, token_budget=args.token_budget,
                                tokens_per_call=args.tokens_per_call, seconds=args.analysis_seconds)
    except (OSError, ValueError):
        parser.error("invalid model fixture, storage settings, passage limits, or analysis limits")
    repository = AcquisitionRepository(jobs, ids)
    try:
        result = run_understanding(
            job.discovery, AcquisitionService(repository, config, PdfFetcher(config)),
            acquisition_seconds=args.acquisition_seconds, vector_path=args.vector_path,
            embedder=embedder, model=FixtureModel(fixture), support=FixtureSupport(fixture), limits=limits,
            chunk_config=chunks,
        )
    except (WorkerBusy, ValueError) as error:
        parser.error(str(error))
    print(result.model_dump_json(exclude={"profiles"}))


if __name__ == "__main__":
    main()

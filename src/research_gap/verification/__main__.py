"""Engine 5 evidence verification on a job whose fast path has finished (live included-plan route).

    python -m research_gap.verification --database DB --session-id S --job-id J --storage DIR --vector-path DIR

Progress is printed to standard error, one JSON line per stage. The `VerificationResult` is printed to
standard output as JSON. Re-running the same command replays the stored result without any call.
Credentials are read from the environment by the existing adapters and are never printed.
"""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

from .contracts import MAX_ROUNDS, VerificationLimits

LOCK = Path("evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json")


def _progress(stage: str, detail: dict) -> None:
    print(json.dumps({"stage": stage, **detail}, ensure_ascii=True, default=str), file=sys.stderr, flush=True)


def settings_from_environment():
    """The fast path's settings (`RG_ENGINE2_SETTINGS`), so Engine 5 runs on the same route and limits."""
    from ..understanding.field_profiles import configured_field_settings

    return configured_field_settings()


@contextmanager
def build(args, settings):
    """The live parts: the same index, acquisition and model wiring as `python -m research_gap.gaps`, and
    the discovery providers and ranker of `jobs.worker --discover`. Yields `run_verification` arguments."""
    import httpx

    from ..acquisition.contracts import AcquisitionConfig
    from ..acquisition.fetcher import PdfFetcher, core_download_key
    from ..acquisition.repository import AcquisitionRepository
    from ..acquisition.service import AcquisitionService
    from ..discovery.providers import Arxiv, Core, OpenAlex
    from ..discovery.ranking import LocalEmbeddings
    from ..acquisition.encoder import JobEncoder
    from ..jobs.contracts import JobIds
    from ..jobs.repository import JobRepository
    from ..rag.contracts import ChunkConfig
    from ..rag.store import PassageIndex
    from ..reranking_evaluation import _verify_lock
    from ..understanding.field_profiles import WireSizeBound
    from ..understanding.strategy_model import OmniRouteExtraction

    embedding_model = os.environ.get("RG_EMBEDDING_MODEL")
    embedding_revision = os.environ.get("RG_EMBEDDING_REVISION")
    if not embedding_model or not embedding_revision:
        raise ValueError("set RG_EMBEDDING_MODEL and RG_EMBEDDING_REVISION to a locally available model")
    repo = AcquisitionRepository(JobRepository(args.database), JobIds(session_id=args.session_id, job_id=args.job_id))
    chunks = ChunkConfig.model_validate(_verify_lock(LOCK)["chunk_config"])
    embedder = JobEncoder(*chunks.embedding_identity.split("@"))
    index = PassageIndex.persistent(repo, chunks, embedder, args.vector_path)
    acquisition_config = AcquisitionConfig(storage_root=args.storage, retry_deadlines=False, fallback_pages=0)
    acquisition = AcquisitionService(repo, acquisition_config,
                                     PdfFetcher(acquisition_config, core_key=core_download_key()))
    with (httpx.Client(headers={"User-Agent": "ResearchGapAssistant/0.1"}) as client,
          httpx.Client(trust_env=False) as gateway_client):
        providers = (OpenAlex(client, os.environ.get("OPENALEX_API_KEY")),
                     Core(client, os.environ.get("CORE_API_KEY", "").strip()),
                     Arxiv(client))
        model = OmniRouteExtraction.configured(gateway_client, settings, WireSizeBound(), qualified=True,
                                               burst=args.burst)
        yield dict(repo=repo, model=model, settings=settings, acquisition=acquisition, index=index,
                   index_config_key=chunks.key, providers=providers,
                   ranker=LocalEmbeddings(embedding_model, embedding_revision))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m research_gap.verification", description=__doc__.split("\n")[0])
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--storage", type=Path, required=True)
    parser.add_argument("--vector-path", type=Path, required=True)
    parser.add_argument("--rounds", type=int, choices=range(1, MAX_ROUNDS + 1), default=MAX_ROUNDS,
                        help="critic rounds; may only lower the limit of 2")
    parser.add_argument("--targeted-checks", action="store_true", help="Use dashboard screening limits")
    parser.add_argument("--burst", type=int, default=5)
    parser.add_argument("--acquisition-seconds", type=float, default=120)
    parser.add_argument("--sequential-index", action="store_true", help="Wait for all critic papers before indexing")
    args = parser.parse_args(argv)
    if not args.database.exists():
        parser.error(f"database not found: {args.database}")
    settings = settings_from_environment()
    if settings.billing_mode != "included_plan":
        parser.error("evidence verification requires the included-plan route")
    limits = VerificationLimits(max_rounds=args.rounds)

    from ..jobs.worker import WorkerBusy
    from .workflow import run_slot, run_verification

    try:
        with run_slot(args.database), build(args, settings) as parts:
            # One run at a time per job database (a second command gets WorkerBusy).
            result = run_verification(**parts, limits=limits, progress=_progress, close_refinements=True,
                                      targeted_checks=args.targeted_checks,
                                      acquisition_seconds=args.acquisition_seconds, overlap_index=not args.sequential_index)
    except (WorkerBusy, ValueError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result.model_dump(mode="json"), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

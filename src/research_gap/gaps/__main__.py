"""Decision-first fast path on a completed discovery job (live included-plan route).

    python -m research_gap.gaps --database DB --session-id S --job-id J --storage DIR --vector-path DIR

Progress is printed to standard error, one JSON line per stage. The decision is printed to standard
output as JSON. Re-running the same command replays every completed stage without model calls.
Credentials are read from the environment by the existing adapters and are never printed.
"""

import argparse
import json
import sys
from pathlib import Path

from .runner import FULL_TEXT_TARGET, FULL_TEXT_TRIES, SCREENED_STUDIES, FastPathConfig, prepare, run_fast_path

LOCK = Path("evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json")


def _progress(stage: str, detail: dict) -> None:
    print(json.dumps({"stage": stage, **detail}, ensure_ascii=True), file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m research_gap.gaps", description=__doc__.split("\n")[0])
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--storage", type=Path, required=True)
    parser.add_argument("--vector-path", type=Path, required=True)
    parser.add_argument("--screened", type=int, default=SCREENED_STUDIES)
    parser.add_argument("--full-text-target", type=int, default=FULL_TEXT_TARGET)
    parser.add_argument("--full-text-tries", type=int, default=FULL_TEXT_TRIES)
    parser.add_argument("--acquisition-seconds", type=float, default=240)
    parser.add_argument("--targeted-checks", action="store_true", help="Plan checks using full-text availability")
    parser.add_argument("--parallel-downloads", action="store_true", help="Overlap up to three PDF transfers")
    parser.add_argument("--burst", type=int, default=5)
    parser.add_argument("--sequential-index", action="store_true",
                        help="Wait for all papers before indexing instead of overlapping acquisition")
    parser.add_argument("--fallback-pages", type=int, default=0,
                        help="layout re-parse pages per PDF; 0 in the fast path (it added no text in the live run "
                             "and cost about 40 s per PDF)")
    parser.add_argument("--through", choices=("compare", "decide"), default="decide",
                        help="stop after the Engine 3 snapshot (compare) or make the decision (decide)")
    args = parser.parse_args(argv)
    if not args.database.exists():
        parser.error(f"database not found: {args.database}")
    try:
        config = FastPathConfig(targeted_checks=args.targeted_checks, screened=args.screened, full_text_target=args.full_text_target,
                                full_text_tries=args.full_text_tries, acquisition_seconds=args.acquisition_seconds)
    except ValueError as error:
        parser.error(str(error))

    import httpx

    from ..acquisition.contracts import AcquisitionConfig
    from ..acquisition.fetcher import PdfFetcher, core_download_key
    from ..acquisition.repository import AcquisitionRepository
    from ..acquisition.service import AcquisitionService
    from ..acquisition.encoder import JobEncoder
    from ..jobs.contracts import JobIds
    from ..jobs.repository import JobRepository
    from ..jobs.worker import WorkerBusy
    from ..llm_config import load_model_environment
    from ..rag.contracts import ChunkConfig
    from ..rag.store import PassageIndex
    from ..reranking_evaluation import _verify_lock
    from ..understanding.field_profiles import WireSizeBound, configured_field_settings
    from ..understanding.strategy_model import OmniRouteExtraction

    repo = AcquisitionRepository(JobRepository(args.database), JobIds(session_id=args.session_id, job_id=args.job_id))
    chunks = ChunkConfig.model_validate(_verify_lock(LOCK)["chunk_config"])
    embedder = JobEncoder(*chunks.embedding_identity.split("@"))
    index = PassageIndex.persistent(repo, chunks, embedder, args.vector_path)
    load_model_environment()
    acquisition_config = AcquisitionConfig(storage_root=args.storage, retry_deadlines=False, fallback_pages=args.fallback_pages)
    acquisition = AcquisitionService(repo, acquisition_config,
                                     PdfFetcher(acquisition_config, core_key=core_download_key()),
                                     parallel_downloads=args.parallel_downloads)
    settings = configured_field_settings()
    if settings.billing_mode != "included_plan":
        parser.error("the fast path requires the included-plan route")
    try:
        with httpx.Client(trust_env=False) as client:
            model = OmniRouteExtraction.configured(client, settings, WireSizeBound(), qualified=True,
                                                   burst=args.burst)
            options = dict(repo=repo, acquisition=acquisition, index=index, model=model, settings=settings,
                           index_config_key=chunks.key, config=config, progress=_progress,
                           overlap_index=not args.sequential_index, balance_screening=True,
                           warm=lambda: embedder.encode_passages(["warm-up"], max_content_tokens=chunks.max_tokens))
            if args.through == "compare":
                from ..comparison.__main__ import _summary

                ready = prepare(**options)
                print(json.dumps({"stages": [item.model_dump(mode="json") for item in ready.timings],
                                  "screened": list(ready.screened),
                                  "unscreened": list(ready.screening.unscreened_study_ids),
                                  "snapshot": _summary(ready.snapshot, replayed=False)}, ensure_ascii=True))
                return 0
            result = run_fast_path(**options)
    except (WorkerBusy, ValueError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result.model_dump(mode="json"), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

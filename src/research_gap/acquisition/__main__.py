"""Process a completed discovery job without changing its discovery response."""

import argparse
from pathlib import Path

from ..jobs.contracts import JobIds
from ..jobs.repository import JobRepository
from ..jobs.worker import WorkerBusy
from .contracts import AcquisitionConfig
from .fetcher import PdfFetcher
from .repository import AcquisitionRepository
from .service import AcquisitionService


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--storage", type=Path, required=True)
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--processing-seconds", type=float, default=45)
    parser.add_argument("--fallback-pages", type=int, default=8)
    args = parser.parse_args()
    ids = JobIds(session_id=args.session_id, job_id=args.job_id)
    jobs = JobRepository(args.database)
    jobs.initialize()
    job = jobs.view(ids)
    if job is None or job.status != "completed" or job.discovery is None:
        parser.error("the job must have a completed discovery result in the supplied session")
    repository = AcquisitionRepository(jobs, ids)
    try:
        config = AcquisitionConfig(storage_root=args.storage, processing_seconds=args.processing_seconds,
                                   fallback_pages=args.fallback_pages)
        result = AcquisitionService(repository, config, PdfFetcher(config)).run(job.discovery, seconds=args.seconds)
    except (ValueError, WorkerBusy) as error:
        parser.error(str(error))
    # Full paper text stays in local storage and SQLite.
    print(result.model_dump_json(exclude={"outcomes"}))


if __name__ == "__main__":
    main()

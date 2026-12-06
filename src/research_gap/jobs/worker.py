"""Run one local fixture job at a time in a separate process."""

import argparse
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import sleep

from pydantic import ValidationError

from ..fixture import load_example
from .contracts import FixtureResult, JobIds
from .repository import JobRepository


class WorkerBusy(Exception):
    """An active worker already owns this database."""


@contextmanager
def worker_slot(database: Path):
    lock_path = database.with_name(f"{database.name}.worker-lock")
    with closing(sqlite3.connect(lock_path, timeout=0, isolation_level=None)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise WorkerBusy("A worker is already active for this database.") from error
            raise
        try:
            yield
        finally:
            lock.rollback()


def fixture_result(path: Path) -> FixtureResult:
    example = load_example(path)
    corpus = next(c for c in example.corpora if c.id == example.starting_corpus_id)
    versions = {version.id: version.study_id for version in example.versions}
    members = set(corpus.document_ids)
    return FixtureResult(
        fixture_id=example.id,
        study_ids=tuple(sorted({
            versions[document.version_id]
            for document in example.documents
            if document.id in members
        })),
    )


class FixtureWorker:
    def __init__(self, repository: JobRepository, fixture: Path):
        self.repository = repository
        self.fixture = fixture

    def run_next(self) -> bool:
        # Keep the slot throughout claim and execution, not just while updating SQLite.
        with worker_slot(self.repository.path):
            job = self.repository.claim()
            if job is None:
                return False
            ids = JobIds(job_id=job.job_id, session_id=job.session_id)
            if job.completed_steps == 0:
                try:
                    result = fixture_result(self.fixture)
                except (OSError, UnicodeError, ValidationError):
                    self.repository.fail(ids, "The local research fixture could not be loaded.")
                    return True
                self.repository.commit(ids, 1, result)
            else:
                result = self.repository.output(ids, 1)
                if result is None:
                    raise RuntimeError("Running job has no committed fixture output")
            self.repository.commit(ids, 2, result)
            return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--once", action="store_true", help="Process at most one queued job")
    args = parser.parse_args()

    repository = JobRepository(args.database)
    repository.initialize()
    worker = FixtureWorker(repository, args.fixture)
    try:
        if args.once:
            worker.run_next()
        else:
            while True:
                if not worker.run_next():
                    sleep(0.5)
    except WorkerBusy as error:
        parser.exit(2, f"{error}\n")
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()

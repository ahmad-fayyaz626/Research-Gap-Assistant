"""Run one local fixture job at a time in a separate process."""

import argparse
import os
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
            if job.coverage != "fixture_only":
                raise ValueError("resume this job using discovery mode")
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


class DiscoveryWorker:
    def __init__(self, repository, providers, ranker, model=None, *, target=25, limits=None, evaluation=False):
        from ..discovery.contracts import Limits

        self.repository, self.providers, self.ranker, self.model = repository, providers, ranker, model
        self.target, self.limits = target, limits or Limits()
        self.evaluation = evaluation

    def run_next(self) -> bool:
        from ..discovery.contracts import DiscoveryRequest
        from ..discovery.repository import Journal
        from ..discovery.workflow import Discovery

        with worker_slot(self.repository.path):
            job = self.repository.claim()
            if job is None or job.status == "awaiting_clarification":
                return False
            ids = JobIds(job_id=job.job_id, session_id=job.session_id)
            request = DiscoveryRequest(
                session=self.repository.session(ids), job_id=ids.job_id,
                target=self.target, limits=self.limits, evaluation=self.evaluation,
            )
            journal = Journal(self.repository, ids, request)
            journal.publish(Discovery(journal, self.providers, self.ranker, self.model).run())
            return True


def run_worker(worker, once: bool) -> None:
    if once:
        worker.run_next()
        return
    while True:
        if not worker.run_next():
            sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture", type=Path)
    mode.add_argument("--discover", action="store_true")
    parser.add_argument("--once", action="store_true", help="Process at most one queued job")
    parser.add_argument("--target", type=int, choices=range(20, 31), default=25)
    parser.add_argument("--evaluation", action="store_true", help="Apply the initial English evaluation scope")
    args = parser.parse_args()

    repository = JobRepository(args.database)
    repository.initialize()
    try:
        if args.fixture:
            run_worker(FixtureWorker(repository, args.fixture), args.once)
        else:
            import httpx
            from ..llm_config import discovery_models, engine1_model_settings, load_model_environment, omniroute_credentials

            from ..discovery.planner import DEFAULT_OMNIROUTE_MODELS, Groq, Ollama, OmniRoute
            from ..discovery.providers import Arxiv, Core, OpenAlex
            from ..discovery.ranking import LocalEmbeddings

            load_model_environment()
            embedding_model = os.environ.get("RG_EMBEDDING_MODEL")
            embedding_revision = os.environ.get("RG_EMBEDDING_REVISION")
            if not embedding_model or not embedding_revision:
                parser.error("set RG_EMBEDDING_MODEL and RG_EMBEDDING_REVISION to a locally available model")
            # Keep the local gateway key off any proxy inherited by the literature client.
            with (
                httpx.Client(headers={"User-Agent": "ResearchGapAssistant/0.1"}) as client,
                httpx.Client(trust_env=False) as gateway_client,
            ):
                providers = (OpenAlex(client, os.environ.get("OPENALEX_API_KEY")),
                             Core(client, os.environ.get("CORE_API_KEY", "").strip()),
                             Arxiv(client))
                groq_key = os.environ.get("GROQ_API_KEY", "").strip()
                groq_model = os.environ.get("RG_GROQ_MODEL", "").strip()
                ollama_model = os.environ.get("RG_OLLAMA_MODEL", "").strip()
                omni_key, omni_url = omniroute_credentials()
                try:
                    omni_models = discovery_models()
                except ValueError as error:
                    parser.error(str(error))
                model = None
                if omni_key or omni_models or omni_url:
                    if not omni_key:
                        parser.error("set OMNIROUTE_API_KEY in .env or the environment to use OmniRoute")
                    models = (
                        tuple(part.strip() for part in omni_models.split(","))
                        if omni_models else DEFAULT_OMNIROUTE_MODELS
                    )
                    try:
                        model = OmniRoute(gateway_client, omni_key, models, omni_url or "http://127.0.0.1:20128/v1",
                                          planning=engine1_model_settings())
                    except ValueError as error:
                        parser.error(str(error))
                elif groq_key:
                    model = Groq(client, groq_key, groq_model) if groq_model else Groq(client, groq_key)
                elif groq_model:
                    parser.error("set GROQ_API_KEY in this terminal to use RG_GROQ_MODEL")
                elif ollama_model:
                    model = Ollama(client, ollama_model)
                ranker = LocalEmbeddings(embedding_model, embedding_revision)
                run_worker(DiscoveryWorker(repository, providers, ranker, model,
                                           target=args.target, evaluation=args.evaluation), args.once)
    except WorkerBusy as error:
        parser.exit(2, f"{error}\n")
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()

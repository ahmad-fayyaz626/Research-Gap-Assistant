"""A seeded Engine 5 job with offline search, screening, PDFs and index (used by EV-T06 onward)."""

import uuid
from pathlib import Path
from unittest import mock

from research_gap.acquisition.contracts import AcquisitionConfig
from research_gap.acquisition.fetcher import PdfFetcher
from research_gap.acquisition.service import AcquisitionService
from research_gap.discovery.contracts import Record
from research_gap.rag.store import PassageIndex
from research_gap.understanding.field_profiles import field_settings
from research_gap.verification.contracts import CriticQuery, VerificationLimits
from research_gap.verification.ingest import ingest_round
from research_gap.verification.search import CriticSearch
from research_gap.verification.store import VerificationLedger, load_fast_path

from comparison.seed import chunk_config
from verification import fixtures
from verification.fakes import Clock, FakeRanker, FrozenProvider, PdfServer, PinnedEncoder, ScreeningModel

SOURCES = ("openalex", "core", "arxiv")


def pool_observations() -> dict[str, tuple[str, str]]:
    """Scripted screening answers: exact abstract sentence -> (field, value), from the dataset pool."""
    return {item["quote"]: (item["field"], item["value"]) for study in fixtures.load()["pool"]["studies"]
            for item in study["screening"]}


def pool_pdfs() -> dict[str, str]:
    return {location: study["full_text"][0] for study in fixtures.load()["pool"]["studies"] if "full_text" in study
            for location in study["record"]["open_pdf_locations"]}


def record(name: str, *, source="openalex", pdf=False, abstract="A synthetic study used by one test.", **changes):
    work = name if source == "arxiv" else f"W-e5-{name}"
    values = dict(source=source, work_id=work, title=f"Synthetic {name}", abstract=abstract,
                  authors=(f"Author {name}",), doi=f"10.5555/e5.{name}", published="2022-01-01", language="en",
                  open_pdf_locations=(f"https://pdf.example.invalid/{name}.pdf",) if pdf else ())
    return Record(**{**values, **changes})


class Engine5Job:
    CRITIC_IDENTITY = "critic-fixture"

    def __init__(self, directory: Path, *, scenario="S1-four-outcomes", padding=0, fixed_ids=False, pdfs=None,
                 critic_settings=None):
        self.directory, self.scenario = directory, scenario
        if fixed_ids:
            ids = iter([uuid.UUID(int=1), uuid.UUID(int=2)])
            with mock.patch("research_gap.jobs.repository.uuid4", lambda: next(ids)):
                self.job = fixtures.seed_job(directory, padding=padding)
        else:
            self.job = fixtures.seed_job(directory, padding=padding)
        self.repo = self.job.repo
        # The ledger and the critic calls share one configuration for strategy `verification`.
        self.critic_settings = critic_settings or field_settings(job_calls=30)
        self.ledger = VerificationLedger(self.repo, self.CRITIC_IDENTITY, self.critic_settings)
        self.request = load_fast_path(self.repo).request
        self.clock = Clock()
        self.settings = field_settings(job_calls=30)
        self.server = PdfServer({**pool_pdfs(), **(pdfs or {})})
        self._wire()

    def _wire(self) -> None:
        config = AcquisitionConfig(storage_root=self.directory / "sources", per_host_interval=0)
        self.acquisition = AcquisitionService(self.repo, config, PdfFetcher(
            config, transport=self.server.transport(), resolver=lambda *_: ("8.8.8.8",)))
        self.index = PassageIndex.persistent(self.repo, chunk_config("pinned-key"), PinnedEncoder(),
                                             self.directory / "vectors")

    @classmethod
    def reopen(cls, other: "Engine5Job") -> "Engine5Job":
        """The same job, database and directories with fresh objects, as after a process restart."""
        from research_gap.acquisition.repository import AcquisitionRepository
        from research_gap.jobs.repository import JobRepository

        self = cls.__new__(cls)
        self.directory, self.scenario, self.job = other.directory, other.scenario, other.job
        self.repo = AcquisitionRepository(JobRepository(other.job.database), other.job.ids)
        self.critic_settings, self.settings = other.critic_settings, other.settings
        self.ledger = VerificationLedger(self.repo, self.CRITIC_IDENTITY, self.critic_settings)
        self.request = load_fast_path(self.repo).request
        self.clock = Clock(other.clock.now)
        self.server = PdfServer(dict(other.server.pages))
        self._wire()
        return self

    # --- search ----------------------------------------------------------------------------------------
    def plan_queries(self, round_index=0, gaps=None, script=None) -> tuple[CriticQuery, ...]:
        items = fixtures.script(script or self.scenario)["rounds"][round_index]["plan"]
        revisions = self.job.revisions
        return tuple(CriticQuery(revision_id=revisions[item["gap"]].id, side=query["side"], terms=query["terms"],
                                 facet=query["facet"])
                     for item in items if gaps is None or item["gap"] in gaps for query in item["queries"])

    def providers(self, scenario=None, sources=SOURCES, extra=None, **options):
        pages = {terms: dict(by_source) for terms, by_source in fixtures.pool_pages(scenario or self.scenario).items()}
        for terms, by_source in (extra or {}).items():
            for source, records in by_source.items():
                pages.setdefault(terms, {})[source] = (*pages.get(terms, {}).get(source, ()), *records)
        return [FrozenProvider(source, {terms: by_source.get(source, ()) for terms, by_source in pages.items()},
                               clock=self.clock, **options) for source in sources]

    def search(self, queries, providers=None, *, round_number=1, ranker=None, limits=VerificationLimits(),
               revisions=None):
        engine = CriticSearch(self.repo, self.ledger, self.request, providers or self.providers(),
                              ranker or FakeRanker(), limits, clock=self.clock, wait=self.clock.wait)
        by_id = {revision.id: revision for revision in self.job.revisions.values()}
        if revisions is None:
            revisions = {query.revision_id: by_id[query.revision_id] for query in queries}
        return engine.run(round_number, queries, revisions, seconds=600)

    # --- ingestion -------------------------------------------------------------------------------------
    def screening_model(self, **options):
        return ScreeningModel(self.settings, pool_observations(), **options)

    def ingest(self, search, *, model=None, limits=VerificationLimits(), round_number=1, corpus_before=None,
               snapshot_before=None, data_before=None, index=None, overlap_index=False):
        return ingest_round(repo=self.repo, round_number=round_number, search=search,
                            model=model or self.screening_model(), settings=self.settings,
                            acquisition=self.acquisition, index=index or self.index,
                            index_config_key=self.job.index_config_key, ledger=self.ledger,
                            corpus_before=corpus_before or self.job.corpus_id,
                            snapshot_before=snapshot_before or self.job.snapshot,
                            data_before=data_before or self.job.data, limits=limits, overlap_index=overlap_index)

    def label(self, study_id: str) -> str:
        names = {value: key for key, value in self.job.labels.items()}
        if study_id in names:
            return names[study_id]
        from research_gap.understanding.preliminary import job_studies
        versions = {fixtures.pool_record(item["label"]).version_id: item["label"]
                    for item in fixtures.load()["pool"]["studies"]}
        study = next(item for item in job_studies(self.repo) if item.id == study_id)
        return versions.get(study.scored_version_id, study.scored_version_id)

    def count(self, sql: str, *values) -> int:
        with self.job.jobs.connect() as db:
            return db.execute(sql, values).fetchone()[0]

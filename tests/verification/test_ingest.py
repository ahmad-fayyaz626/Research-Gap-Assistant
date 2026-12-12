"""EV-T06: critic studies go through screening, admission, selective full text, indexing and Engine 3."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Doc
from unittest import TestCase

import httpx

from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.comparison.repository import ComparisonRepository
from research_gap.discovery.providers import OpenAlex
from research_gap.jobs.worker import worker_slot
from research_gap.understanding.preliminary import load_critic_screening, screen_studies
from research_gap.verification.contracts import VerificationLimits
from research_gap.verification.ingest import readable_full_text

from verification import fixtures
from verification.fakes import Crash, FakeRanker, FrozenProvider, failing
from verification.harness import Engine5Job, record


class Case(TestCase):
    scenario, padding, fixed_ids = "S1-four-outcomes", 0, False

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.e5 = Engine5Job(self.directory, scenario=self.scenario, padding=self.padding, fixed_ids=self.fixed_ids)

    def custom(self, records, *, side="counter", ranker=None, gap="G1"):
        """A one-query round whose provider page holds the given records."""
        revision = self.e5.job.revisions[gap]
        query = self.e5.plan_queries(gaps=[gap])[0].model_copy(update={"terms": f"custom {gap}", "side": side})
        sources = {}
        for item in records:
            sources.setdefault(item.source, []).append(item)
        providers = [FrozenProvider(source, {query.terms: tuple(items)}) for source, items in sources.items()]
        return self.e5.search((query,), providers, ranker=ranker, revisions={revision.id: revision})

    def screening_rows(self, status=None):
        sql = "SELECT count(*) FROM engine2_strategy_calls WHERE strategy='verification_screening'"
        return self.e5.count(sql + (" AND status=?" if status else ""), *((status,) if status else ()))


class TenStudies(Case):
    scenario, padding = "S4-caps", 19

    def test_ten_studies_take_two_concurrent_screening_calls(self):  # T06-1
        search = self.e5.search(self.e5.plan_queries())
        self.assertEqual(len(search.selected), 10)
        model = self.e5.screening_model(burst=2)
        result = self.e5.ingest(search, model=model).round
        self.assertEqual((len(model.calls), model.peak, result.screen_calls), (2, 2, 2))
        stored = self.e5.count("""SELECT count(*) FROM engine2_strategy_plans WHERE strategy='verification_screening'
            AND document_id='@screening:round1' AND operation='result:round1'""")
        self.assertEqual(stored, 1)
        self.assertEqual(len(result.screened), 10)

    def test_screening_replays_with_zero_calls(self):  # T06-2
        search = self.e5.search(self.e5.plan_queries())
        first = self.e5.ingest(search, overlap_index=True).round
        saved = load_critic_screening(self.e5.repo)
        model = self.e5.screening_model()
        again = self.e5.ingest(search, model=model).round
        self.assertEqual((model.calls, load_critic_screening(self.e5.repo)), ([], saved))
        self.assertEqual(again.model_copy(update={"seconds": 0}), first.model_copy(update={"seconds": 0}))

    def test_one_call_left_screens_one_batch_and_records_the_rest(self):  # T06-3
        search = self.e5.search(self.e5.plan_queries())
        with self.e5.job.jobs.write() as db:
            for number in range(15):   # 15 of the 16 Engine 5 calls are already used
                db.execute("""INSERT INTO engine2_strategy_calls(session_id, job_id, strategy, document_id, operation_id,
                    evidence_ids, input_reserved, output_reserved, cost_reserved, status, reply, elapsed)
                    VALUES (?, ?, 'verification', '@verification', ?, '[]', 1, 1, NULL, 'settled', NULL, 0)""",
                           (*self.e5.repo.scope, f"used:{number}"))
        model = self.e5.screening_model(burst=2)
        result = self.e5.ingest(search, model=model).round
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(sorted(result.unscreened.values()), ["screening_budget"] * 5)
        self.assertEqual(len(result.screened), 5)
        self.assertEqual(self.e5.ledger.calls_used(), 16)

    def test_a_crash_during_screening_replays_the_settled_batch_and_retries_the_other(self):  # T06-11
        search = self.e5.search(self.e5.plan_queries())
        limits = VerificationLimits(max_screen_calls=3, max_checks_per_round=1)
        with self.assertRaises(Crash):
            self.e5.ingest(search, model=self.e5.screening_model(crash_on=2), limits=limits)
        self.assertEqual((self.screening_rows("settled"), self.screening_rows("pending")), (1, 1))
        model = self.e5.screening_model()
        result = self.e5.ingest(search, model=model, limits=limits).round
        self.assertEqual(len(model.calls), 1)
        self.assertEqual((self.screening_rows(), self.screening_rows("unresolved")), (3, 1))
        self.assertEqual(len(result.screened), 10)


class Selective(Case):
    def test_no_abstract_costs_no_call(self):  # T06-4
        search = self.custom([record("noabs", abstract=None), record("withabs")])
        model = self.e5.screening_model()
        result = self.e5.ingest(search, model=model).round
        self.assertEqual(len(model.calls), 1)
        sent = json.loads(model.calls[0]["messages"][1]["content"])
        self.assertEqual(len(sent["papers"]), 1)
        noabs = next(study.id for study in search.selected if study.versions[0].work_id == "W-e5-noabs")
        self.assertEqual(result.unscreened, {noabs: "no_abstract"})

    def test_at_most_four_tries_and_two_full_texts(self):  # T06-5
        names = [f"pdf{number}" for number in range(1, 6)]
        self.e5.server.pages.update({f"https://pdf.example.invalid/{name}.pdf": f"Full text of {name}. It works."
                                     for name in names[1:]})
        ranker = FakeRanker({f"Synthetic {name}": 10.0 - number for number, name in enumerate(names)})
        search = self.custom([record(name, pdf=True) for name in names], ranker=ranker)
        result = self.e5.ingest(search).round
        ids = {study.versions[0].work_id.removeprefix("W-e5-"): study.id for study in search.selected}
        self.assertEqual(result.tried, tuple(ids[name] for name in names[:4]))
        self.assertEqual(self.e5.server.requests, [f"https://pdf.example.invalid/{name}.pdf" for name in names[:3]])
        self.assertEqual(result.full_text, (ids["pdf2"], ids["pdf3"]))
        outcomes = {item.study_id: item for item in (self.e5.repo.get(ids[name]) for name in names)}
        for name in ("pdf4", "pdf5"):
            self.assertEqual((outcomes[ids[name]].document.availability, outcomes[ids[name]].failure_reason),
                             ("abstract_only", "full_text_not_requested"))

    def test_attempted_but_not_analysed(self):  # T06-13
        search = self.custom([record("broken", pdf=True), fixtures.pool_record("N1")])
        result = self.e5.ingest(search).round
        broken = next(study.id for study in search.selected if study.versions[0].work_id == "W-e5-broken")
        n1 = next(study.id for study in search.selected if study.id != broken)
        self.assertIn(broken, result.admitted)
        self.assertNotIn(broken, result.analysed)
        self.assertIn(n1, result.analysed)
        self.assertEqual(result.attempted_studies, 8)

    def test_an_arxiv_pdf_is_attached_only_to_the_arxiv_version(self):  # T06-14
        row = {"id": "https://openalex.org/W-e5-twin", "title": "Twin", "doi": "https://doi.org/10.5555/e5.twin",
               "primary_location": {"is_oa": False, "version": "publishedVersion",
                                    "landing_page_url": "https://doi.org/10.5555/e5.twin"},
               "best_oa_location": {"is_oa": True, "version": "submittedVersion",
                                    "landing_page_url": "https://arxiv.org/abs/2999.00077v1",
                                    "pdf_url": "https://arxiv.org/pdf/2999.00077v1"}}
        published = OpenAlex(httpx.Client()).record(row)
        self.assertEqual((published.open_pdf_locations, published.arxiv_id), ((), "2999.00077v1"))
        twin = published.model_copy(update={"abstract": "The published twin.", "authors": ("Twin Author",),
                                            "published": "2023-01-01", "language": "en", "title": "Twin (published)"})
        preprint = record("2999.00077v1", source="arxiv", arxiv_id="2999.00077", doi=None, title="Twin",
                          abstract="The preprint twin.", authors=("Twin Author",), published="2022-06-01")
        self.e5.server.pages["https://arxiv.org/pdf/2999.00077v1"] = "Preprint full text. It reports results."
        search = self.custom([twin, preprint], ranker=FakeRanker({"Twin (published)": 2.0, "Twin": 1.0}))
        study = search.selected[0]
        self.assertEqual((len(search.selected), study.scored_version_id), (1, twin.version_id))
        self.e5.ingest(search)
        outcome = self.e5.repo.get(study.id)
        self.assertEqual((outcome.acquired_version_id, outcome.document.availability),
                         (preprint.version_id, "full_text"))


class Corpus(Case):
    def test_admission_stops_at_forty_five(self):  # T06-6
        search = self.e5.search(self.e5.plan_queries())
        self.assertEqual(len(search.selected), 4)
        with worker_slot(self.e5.job.jobs.path):
            for number in range(38):
                self.e5.repo.admit(f"e5-late-{number:02d}", "late", 45)
        result = self.e5.ingest(search).round
        self.assertEqual((len(result.admitted), result.cap_reached, result.attempted_studies), (1, True, 45))

    def test_new_corpus_is_a_strict_superset_and_old_snapshots_stay(self):  # T06-7, T06-8, T06-9
        before_digest = self.digest(self.e5.job.corpus_id)
        result = self.e5.ingest(self.e5.search(self.e5.plan_queries()))
        ingested = result.round
        self.assertNotEqual(ingested.corpus_id_after, ingested.corpus_id_before)
        old, new = self.documents(ingested.corpus_id_before), self.documents(ingested.corpus_id_after)
        self.assertTrue(old < new)
        with worker_slot(self.e5.job.jobs.path):
            stored = ComparisonRepository(self.e5.repo).get(self.e5.job.snapshot.snapshot_id)
        self.assertEqual(stored, self.e5.job.snapshot)
        self.assertEqual(self.digest(self.e5.job.corpus_id), before_digest)                       # T06-9
        rows = {row.study_id: row for row in result.snapshot.matrix.rows}
        expected = {"N1": {"methods", "findings"}, "N2": {"datasets"}, "N3": {"methods", "findings"},
                    "N6": {"datasets"}}
        for study_id in ingested.admitted:                                                     # T06-8
            row = rows[study_id]
            self.assertTrue(row.title)
            stated = {field for field, cell in row.cells.items() if cell.status == "abstract_stated"}
            self.assertEqual(stated, expected[self.e5.label(study_id)])
        self.assertEqual(sorted(map(self.e5.label, ingested.analysed)), ["N1", "N2", "N3", "N6"])
        self.assertEqual(sorted(map(self.e5.label, ingested.full_text)), ["N1"])

    def test_an_outage_round_changes_nothing(self):  # T06-12
        search = self.e5.search(self.e5.plan_queries(), [failing(source) for source in ("openalex", "core", "arxiv")])
        attempted = self.e5.count("SELECT count(*) FROM study_attempts")
        model = self.e5.screening_model()
        result = self.e5.ingest(search, model=model)
        self.assertEqual((model.calls, result.round.corpus_id_after, result.snapshot),
                         ([], self.e5.job.corpus_id, self.e5.job.snapshot))
        self.assertEqual(self.e5.count("SELECT count(*) FROM study_attempts"), attempted)

    def documents(self, corpus_id):
        with self.e5.job.jobs.connect() as db:
            return set(json.loads(db.execute("SELECT document_ids FROM corpus_snapshots WHERE corpus_id=?",
                                             (corpus_id,)).fetchone()[0]))

    def digest(self, corpus_id):
        with worker_slot(self.e5.job.jobs.path):
            return load_comparison_input(self.e5.repo, corpus_id=corpus_id,
                                         index_config_key=self.e5.job.index_config_key).input_digest


class CrashBeforeIndexing(Case):
    def test_a_crash_after_admission_resumes_without_duplicates(self):  # T06-10
        search = self.e5.search(self.e5.plan_queries())
        real = self.e5.index

        class Crashing:
            repository = real.repository

            def index(self, outcome):
                raise Crash("worker killed before indexing")
        with self.assertRaises(Crash):
            self.e5.ingest(search, index=Crashing())
        attempts = self.e5.count("SELECT count(*) FROM study_attempts")
        with self.e5.job.jobs.connect() as db:
            committed = sorted(row[0] for row in db.execute("SELECT document_id FROM source_documents"))
        requests = list(self.e5.server.requests)
        self.assertEqual(len(committed), 6 + len(search.selected))
        result = self.e5.ingest(search).round
        self.assertEqual(self.e5.count("SELECT count(*) FROM study_attempts"), attempts)
        self.assertEqual(self.e5.server.requests, requests)            # nothing downloaded again
        self.assertEqual(sorted(result.indexed), sorted(result.admitted))
        self.assertEqual(self.documents(result.corpus_id_after), set(committed))

    def documents(self, corpus_id):
        with self.e5.job.jobs.connect() as db:
            return set(json.loads(db.execute("SELECT document_ids FROM corpus_snapshots WHERE corpus_id=?",
                                             (corpus_id,)).fetchone()[0]))


class ScreenStudies(Case):
    def test_screen_studies_refuses_another_model_route(self):
        model = self.e5.screening_model()
        model.route = "other/route"
        with self.assertRaisesRegex(ValueError, "configured model route"):
            screen_studies(self.e5.repo, model, self.e5.settings, (), round_number=1, max_calls=2, remaining_calls=16)


class ReportTests(TestCase):
    def test_a_partially_parsed_full_text_counts_as_full_text(self):  # T06-15
        readable = [Doc(availability="full_text", parsing=parsing) for parsing in ("parsed", "partial")]
        unreadable = [Doc(availability="full_text", parsing=parsing) for parsing in ("failed", "unavailable")]
        unreadable.append(Doc(availability="abstract_only", parsing="parsed"))
        self.assertEqual([readable_full_text(doc) for doc in readable], [True, True])
        self.assertEqual([readable_full_text(doc) for doc in unreadable], [False, False, False])

"""EV-T04: the critic study registry and the shortlist seam (EV-L, F1, F2, F3, F7, F8)."""

import json
import uuid
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

import httpx

from research_gap.acquisition.contracts import AcquisitionConfig
from research_gap.acquisition.fetcher import PdfFetcher
from research_gap.acquisition.service import AcquisitionService
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.discovery.contracts import RankedStudy
from research_gap.jobs.worker import worker_slot
from research_gap.rag.contracts import ChunkConfig
from research_gap.rag.store import PassageIndex
from research_gap.understanding.contracts import FIELDS, FieldEvidence
from research_gap.understanding.field_profiles import WireSizeBound, field_settings
from research_gap.understanding.on_demand import EvidenceRequest, investigate_paper
from research_gap.understanding.preliminary import (AbstractSpan, PreliminaryObservation, PreliminaryPaper,
                                                    PreliminaryRun, job_studies, load_critic_screening,
                                                    load_preliminary_profiles, resolve_abstract_span)
from research_gap.understanding.strategy_contracts import InferenceReply, StrategySettings, StrategyUsage
from research_gap.understanding.strategy_store import StrategyStore
from research_gap.verification import registry
from research_gap.verification.store import ON_DEMAND_STRATEGY, SCREENING_STRATEGY, VerificationLedger, load_fast_path

from comparison.seed import _index, _outcome, _save_on_demand, _study_shape
from test_rag import FixtureEncoder
from verification import fixtures

# Engine 3 input digest and snapshot of the engine5-critic-v1 starting corpus with session and job IDs
# fixed to UUID(int=1) and UUID(int=2), computed on commit 630168e, before any EV-T04 change.
BASELINE_DIGEST = "ce341684636ec475d7fdf553b47941fa190cd25594119194e0ce8e5abedb631d"
BASELINE_SNAPSHOT = "a36118733db3fb231f05f06368c2f57e27b5b46d0080e9388b57eca6e20a6886"
N1_ENERGY = "Each federated training round uses 1.8 J of energy on the device."


def seeded(directory: Path, **options):
    ids = iter([uuid.UUID(int=1), uuid.UUID(int=2)])
    with mock.patch("research_gap.jobs.repository.uuid4", lambda: next(ids)):
        return fixtures.seed_job(directory, **options)


def critic(label: str, rank: int) -> RankedStudy:
    record = fixtures.pool_record(label)
    return RankedStudy(id=f"e5-{label.lower()}", versions=(record,), scored_version_id=record.version_id,
                       rank=rank, score=0.5, fields=("title", "abstract"))


def digest(job, corpus_id=None) -> str:
    with worker_slot(job.jobs.path):
        return load_comparison_input(job.repo, corpus_id=corpus_id or job.corpus_id,
                                     index_config_key=job.index_config_key).input_digest


def critic_paper(label: str) -> PreliminaryPaper:
    item = next(entry for entry in fixtures.load()["pool"]["studies"] if entry["label"] == label)
    record = fixtures.pool_record(label)
    fields, evidence = dict.fromkeys(FIELDS), {}
    for observation in item["screening"]:
        start = record.abstract.index(observation["quote"])
        fields[observation["field"]] = PreliminaryObservation(value=observation["value"], evidence=AbstractSpan(
            version_id=record.version_id, abstract_sha256=sha256(record.abstract.encode()).hexdigest(),
            start=start, end=start + len(observation["quote"]), quote=observation["quote"]))
        evidence[observation["field"]] = FieldEvidence(status="stated", evidence_level="abstract")
    for name in FIELDS:
        evidence.setdefault(name, FieldEvidence(status="not_stated_in_abstract", evidence_level="abstract",
                                                reason="no_observation_in_examined_abstract"))
    return PreliminaryPaper(study_id=f"e5-{label.lower()}", version_id=record.version_id, title=record.title,
                            evidence_level="abstract", status="screened", fields=fields, field_evidence=evidence)


def store_critic_screening(job, round_number: int, labels) -> PreliminaryRun:
    usage = StrategyUsage(calls=1, input_tokens=10, output_tokens=5, cached_input_tokens=0, reasoning_tokens=0,
                          charged_tokens=15, charged_input_tokens=10, charged_output_tokens=5, unresolved_calls=0,
                          inference_seconds=0, elapsed_seconds=0)
    run = PreliminaryRun(session_id=job.ids.session_id, job_id=job.ids.job_id, model="fixture", evidence_level="abstract",
                         papers=tuple(critic_paper(label) for label in labels), usage=usage)
    with worker_slot(job.jobs.path):
        StrategyStore(job.repo, SCREENING_STRATEGY, "test", StrategySettings()).plan(
            f"@screening:round{round_number}", f"result:round{round_number}", run.model_dump(mode="json"))
    return run


def ingest_n1(job, *, on_demand: bool):
    """Commit and index N1's full text as a critic document, as EV-T06 will (seed write paths)."""
    record = fixtures.pool_record("N1")
    page = next(entry for entry in fixtures.load()["pool"]["studies"] if entry["label"] == "N1")["full_text"][0]
    work = record.version_id.removeprefix("openalex:")
    study = _study_shape({
        "study_id": "e5-n1", "title": record.title, "scored_version_id": work,
        "versions": [{"version_id": work, "kind": "published", "abstract": record.abstract}],
        "acquired": {"version_id": work, "document_id": "e5-n1-doc", "availability": "full_text",
                     "parsing": "parsed", "pages": [page]},
        "passages": [{"id": "e5-n1-p1", "kind": "index_passage", "config_key": "pinned-key",
                      "document_id": "e5-n1-doc", "page": 1, "start": page.index(N1_ENERGY), "quote": N1_ENERGY}]})
    outcome = _outcome(job.ids, study)
    with worker_slot(job.jobs.path):
        job.repo.admit("e5-n1", "critic", 45)
        job.repo.commit(outcome)
        _index(job.repo, study, outcome)
        if on_demand:
            _save_on_demand(StrategyStore(job.repo, ON_DEMAND_STRATEGY, "test", StrategySettings()), study,
                            "e5-n1-doc", {"version_id": work, "request_id": "critic-check-1", "status": "verified",
                                          "claim": N1_ENERGY, "citations": ["e5-n1-p1"], "verdict": "fully_supported",
                                          "field": "findings", "index_config_key": "pinned-key",
                                          "clause_support": [[N1_ENERGY, [["e5-n1-p1", N1_ENERGY, None]]]]})
        corpus, _, _ = job.repo.summary()
    return outcome, corpus


class Case(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.job = seeded(self.directory)
        self.ledger = VerificationLedger(self.job.repo, "fixture-model", StrategySettings())

    def register(self, round_number, *labels, start=26):
        studies = tuple(critic(label, start + number) for number, label in enumerate(labels))
        return registry.register(self.job.repo, round_number, studies, self.ledger)


class DigestTests(Case):
    def test_digest_and_snapshot_are_unchanged_without_critic_data(self):  # T04-1
        self.assertEqual(digest(self.job), BASELINE_DIGEST)
        self.assertEqual(self.job.snapshot.snapshot_id, BASELINE_SNAPSHOT)

    def test_registering_critic_studies_leaves_the_fast_path_corpus_digest_unchanged(self):  # T04-2
        self.register(1, "N1", "N2")
        store_critic_screening(self.job, 1, ["N1", "N2"])
        self.assertEqual(digest(self.job), BASELINE_DIGEST)
        ingest_n1(self.job, on_demand=True)   # a critic document in a later corpus, not in c0
        self.assertEqual(digest(self.job), BASELINE_DIGEST)


class RegistryTests(Case):
    def test_job_studies_without_critic_rounds_is_the_shortlist(self):  # T04-3
        shortlist = self.job.jobs.view(self.job.ids).discovery.selected
        self.assertEqual(job_studies(self.job.repo), tuple(shortlist))
        self.assertEqual(registry.critic_studies(self.job.repo), ())

    def test_rounds_follow_the_shortlist_in_rank_order_and_replay_does_not_duplicate(self):  # T04-4
        shortlist = tuple(self.job.jobs.view(self.job.ids).discovery.selected)
        self.register(1, "N2", "N1")
        self.register(2, "N3", start=28)
        self.register(1, "N2", "N1")                      # replay
        names = [study.id for study in job_studies(self.job.repo)]
        self.assertEqual(names, [*(study.id for study in shortlist), "e5-n2", "e5-n1", "e5-n3"])
        self.assertEqual([study.rank for study in registry.critic_studies(self.job.repo)], [26, 27, 28])

    def test_a_shortlisted_or_earlier_study_cannot_be_registered(self):  # T04-5
        taken = RankedStudy.model_validate({**critic("N1", 26).model_dump(), "id": "e5-a"})
        with self.assertRaisesRegex(ValueError, "already on the shortlist"):
            registry.register(self.job.repo, 1, (taken,), self.ledger)
        self.register(1, "N1")
        with self.assertRaisesRegex(ValueError, "earlier round"):
            self.register(2, "N1", start=27)
        self.assertEqual(len(registry.critic_studies(self.job.repo)), 1)


class ScreeningTests(Case):
    def stored(self):
        with self.job.jobs.connect() as db:
            return db.execute("""SELECT payload FROM engine2_strategy_plans WHERE strategy='screening_v3'
                AND document_id='@screening' AND operation='result'""").fetchone()[0]

    def test_without_critic_screening_the_result_is_the_stored_fast_path_result(self):  # T04-6
        from research_gap.understanding.preliminary import _decode_saved_screening
        expected = _decode_saved_screening(json.loads(self.stored())).model_dump_json()
        self.assertEqual(load_preliminary_profiles(self.job.repo).model_dump_json(), expected)
        self.register(1, "N1")
        self.assertEqual(load_preliminary_profiles(self.job.repo).model_dump_json(), expected)
        self.assertIsNone(load_critic_screening(self.job.repo))

    def test_critic_screening_is_merged_after_the_fast_path_papers(self):  # T04-7
        before = load_preliminary_profiles(self.job.repo)
        self.register(1, "N1", "N2")
        store_critic_screening(self.job, 1, ["N1"])
        store_critic_screening(self.job, 2, ["N2"])
        merged = load_preliminary_profiles(self.job.repo)
        self.assertEqual(merged.papers[:len(before.papers)], before.papers)
        self.assertEqual([paper.study_id for paper in merged.papers[len(before.papers):]], ["e5-n1", "e5-n2"])
        self.assertEqual((merged.unscreened_study_ids, merged.usage), (before.unscreened_study_ids, before.usage))
        self.assertEqual([paper.study_id for paper in load_critic_screening(self.job.repo).papers],
                         ["e5-n1", "e5-n2"])

    def test_abstract_spans_of_critic_studies_resolve(self):  # T04-8
        span = critic_paper("N1").fields["findings"].evidence
        self.assertFalse(resolve_abstract_span(self.job.repo, "e5-n1", span))   # not registered yet
        self.register(1, "N1")
        self.assertTrue(resolve_abstract_span(self.job.repo, "e5-n1", span))
        shifted = span.model_copy(update={"start": span.start + 1, "end": span.end + 1})
        self.assertFalse(resolve_abstract_span(self.job.repo, "e5-n1", shifted))


class OnDemandTests(Case):
    def model(self, settings, calls):
        def complete(payload, timeout):
            sent = json.loads(payload["messages"][1]["content"])
            calls.append(sent)
            if "ranked_passages" in sent:
                hit = sent["ranked_passages"][0]
                answer = {"claim": hit["text"], "evidence_ids": [hit["id"]], "follow_up": None}
            else:
                answer = {"verdict": "fully_supported", "reason": "Quoted.", "scope_qualifiers": [],
                          "uncovered_parts": [], "narrower_claim": None, "narrowing_quote": None,
                          "clauses": [{"claim": clause, "spans": [
                              {"passage_id": p["id"], "quote": p["text"], "qualifier": None}
                              for p in sent["evidence"]]} for clause in sent["claim_clauses"]]}
            return InferenceReply(content=json.dumps(answer), served_model=settings.model, input_tokens=60,
                                  output_tokens=30)
        return SimpleNamespace(route=settings.model, identity="critic-fixture", input_size=WireSizeBound().input_size,
                               complete=complete)

    def index(self):
        index = PassageIndex.persistent(self.job.repo, ChunkConfig(embedding_identity=FixtureEncoder.identity),
                                        FixtureEncoder(), self.directory / "vectors")
        return index

    def strategies(self):
        with self.job.jobs.connect() as db:
            return sorted({row[0] for row in db.execute("SELECT strategy FROM engine2_strategy_calls")})

    def test_critic_study_is_read_under_the_verification_strategy_and_replays(self):  # T04-9
        self.register(1, "N1")
        outcome, _ = ingest_n1(self.job, on_demand=False)
        index = self.index()
        with worker_slot(self.job.jobs.path):
            index.index(outcome)
        settings, calls = field_settings(job_calls=30), []
        request = EvidenceRequest(study_id="e5-n1", question="How much energy does a training round use?",
                                  field="findings")
        first = investigate_paper(index, request, self.model(settings, calls), settings,
                                  strategy=ON_DEMAND_STRATEGY)
        self.assertEqual(first.status, "verified")
        self.assertEqual(self.strategies(), [ON_DEMAND_STRATEGY])
        used = len(calls)
        self.assertGreater(used, 0)
        again = investigate_paper(index, request, self.model(settings, calls), settings,
                                  strategy=ON_DEMAND_STRATEGY)
        self.assertEqual((again, len(calls)), (first, used))
        with self.job.jobs.connect() as db:
            stored = db.execute("""SELECT count(*) FROM engine2_strategy_plans WHERE strategy=?
                AND document_id='e5-n1-doc' AND operation LIKE 'evidence-%:result'""",
                                (ON_DEMAND_STRATEGY,)).fetchone()[0]
        self.assertEqual(stored, 1)

    def test_default_strategy_is_on_demand_and_unregistered_studies_are_refused(self):  # T04-10
        _, _ = ingest_n1(self.job, on_demand=False)
        settings = field_settings(job_calls=30)
        request = EvidenceRequest(study_id="e5-n1", question="Energy?", field="findings")
        with self.assertRaisesRegex(ValueError, "on the shortlist"):
            investigate_paper(self.index(), request, self.model(settings, []), settings)

    def test_engine3_adapter_reads_a_critic_study_with_screening_and_a_verified_answer(self):  # T04-11
        self.register(1, "N1")
        store_critic_screening(self.job, 1, ["N1"])
        _, corpus = ingest_n1(self.job, on_demand=True)
        self.assertNotEqual(corpus.id, self.job.corpus_id)
        with worker_slot(self.job.jobs.path):
            data = load_comparison_input(self.job.repo, corpus_id=corpus.id, index_config_key=self.job.index_config_key)
        study = next(item for item in data.studies if item.study_id == "e5-n1")
        self.assertNotIn("title_unavailable:e5-n1", data.diagnostics)
        self.assertEqual({item.field for item in study.observations}, {"methods", "findings"})
        verified = [claim for claim in study.claims if claim.value == N1_ENERGY]
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0].tier_reasons, ())
        snapshot, _ = ComparisonEngine().run(self.job.repo, corpus.id, self.job.index_config_key)
        self.assertIn("e5-n1", {row.study_id for row in snapshot.matrix.rows})


class AcquisitionTests(Case):
    def service(self, fetched):
        def handler(request):
            fetched.append(str(request.url))
            return httpx.Response(404)
        config = AcquisitionConfig(storage_root=self.directory / "sources", per_host_interval=0)
        return AcquisitionService(self.job.repo, config, PdfFetcher(config, transport=httpx.MockTransport(handler),
                                                                    resolver=lambda *_: ("8.8.8.8",)))

    def test_shortlist_run_is_unchanged_and_reports_the_shortlist_corpus(self):  # T04-12, F8
        discovery = self.job.jobs.view(self.job.ids).discovery
        fetched = []
        before = self.service(fetched).run(discovery, seconds=60)
        self.assertEqual(before.corpus.id, self.job.corpus_id)
        self.register(1, "N1")
        ingest_n1(self.job, on_demand=False)
        after = self.service(fetched).run(discovery, seconds=60)
        self.assertEqual((after.corpus.id, after.outcomes, fetched), (self.job.corpus_id, before.outcomes, []))

    def test_run_studies_admits_up_to_the_45_study_ledger(self):  # T04-13
        with worker_slot(self.job.jobs.path):
            for number in range(38):                       # 6 starting + 38 = 44 attempted
                self.job.repo.admit(f"e5-padding-{number:02d}", "padding", 45)
        studies = self.register(1, "N2", "N3")
        fetched = []
        batch = self.service(fetched).run_studies(studies, seconds=60, full_text_studies=(), full_text_target=0)
        self.assertEqual([item.study_id for item in batch.outcomes], ["e5-n2"])
        self.assertTrue(batch.cap_reached)
        self.assertEqual((batch.attempted_studies, fetched), (45, []))
        self.assertEqual(batch.outcomes[0].document.availability, "abstract_only")

    def test_fast_path_replay_parts_are_unchanged_with_critic_data(self):  # T04-14
        before = load_fast_path(self.job.repo)
        self.register(1, "N1")
        store_critic_screening(self.job, 1, ["N1"])
        ingest_n1(self.job, on_demand=True)
        discovery = self.job.jobs.view(self.job.ids).discovery
        batch = self.service([]).run(discovery, seconds=60, full_text_studies=(), full_text_target=0)
        self.assertEqual(batch.corpus.id, self.job.corpus_id)
        snapshot, replayed = ComparisonEngine().run(self.job.repo, batch.corpus.id, self.job.index_config_key)
        self.assertEqual((snapshot.snapshot_id, replayed), (self.job.snapshot.snapshot_id, True))
        after = load_fast_path(self.job.repo)
        self.assertEqual((after.decision, after.gaps), (before.decision, before.gaps))

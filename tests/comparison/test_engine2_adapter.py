"""Decision A adapter (final plan §5): read-only loading, citation resolution, identity and digest."""

import copy
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from research_gap.acquisition.contracts import AcquisitionOutcome
from research_gap.acquisition.repository import stable_key
from research_gap.comparison.engine2_adapter import ADAPTER_REVISION, load_comparison_input
from research_gap.contracts import PaperVersion, ProviderReference, SourceDocument
from research_gap.jobs.repository import JobRepository
from research_gap.understanding.strategy_contracts import StrategySettings
from research_gap.understanding.strategy_store import StrategyStore

from .seed import SEED_CONFIGURATION, engine2_version, index_key, scenario, seed_scenario

SRC = Path(__file__).resolve().parents[2] / "src"


def table_counts(database: Path) -> dict[str, int]:
    with closing(sqlite3.connect(database)) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {name: db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in tables}


def file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


class AdapterTestCase(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))

    def seed(self, spec, name="db.sqlite"):
        return seed_scenario(self.directory / name, spec)

    def load(self, seeded, corpus_id=None):
        return load_comparison_input(seeded.repository(), corpus_id=corpus_id or seeded.corpus_id,
                                     index_config_key=seeded.index_config_key)


class CitationResolutionTests(AdapterTestCase):
    def test_slice_and_index_passage_citations_resolve(self):
        study, = self.load(self.seed(scenario("sc09-challenged-negative"))).studies
        claims = {item.claim_id: item for item in study.claims}
        negative, answer = claims["sc09-metrics-negative"], claims["sc09-od-energy"]
        self.assertEqual([(c.kind, c.resolved) for c in negative.citations], [("analysis_slice", True)])
        self.assertEqual([(c.kind, c.resolved) for c in answer.citations], [("index_passage", True)])
        self.assertEqual(negative.citations[0].version_id, engine2_version("energy-v1"))
        self.assertEqual((negative.polarity, answer.polarity), ("explicit_negative", None))

    def test_strategy_c_claim_can_cite_an_abstract_index_passage(self):
        study, = self.load(self.seed(scenario("sc11-abstract-only-unreported"))).studies
        claim, = study.claims
        self.assertEqual((claim.tier, claim.citations[0].kind, claim.citations[0].page), ("verified", "index_passage", None))

    def test_one_character_shift_and_missing_record_are_audit_only(self):
        study, = self.load(self.seed(scenario("sc07-citation-integrity"))).studies
        claims = {item.claim_id: item for item in study.claims}
        shifted = claims["sc07-methods"].citations[0]
        self.assertEqual((shifted.start, shifted.resolved, shifted.kind), (1, False, "analysis_slice"))
        missing = claims["sc07-datasets"].citations[0]
        self.assertEqual((missing.kind, missing.resolved), ("missing_record", False))
        self.assertEqual(claims["sc07-metrics"].tier, "verified")

    def test_on_demand_result_under_another_index_key_is_audit_only(self):
        study, = self.load(self.seed(scenario("sc08-on-demand-results"))).studies
        wrong = next(item for item in study.claims if item.claim_id == "sc08-od-wrongkey")
        self.assertEqual((wrong.tier, wrong.tier_reasons), ("audit_only", ("wrong_index_config",)))
        self.assertTrue(wrong.citations[0].resolved)

    def test_profile_identity_mismatch_sends_every_profile_claim_to_audit(self):
        spec = copy.deepcopy(scenario("sc09-challenged-negative"))
        spec["studies"][0]["profile"]["version_id"] = "energy-v2"
        loaded = self.load(self.seed(spec))
        study, = loaded.studies
        negative = next(item for item in study.claims if item.claim_id == "sc09-metrics-negative")
        self.assertEqual((negative.tier, negative.tier_reasons), ("audit_only", ("profile_identity_mismatch",)))
        self.assertIn("engine2_profile_version:" + engine2_version("energy-v2"), negative.engine2_notes)
        self.assertIn("profile_identity_mismatch:energy", loaded.diagnostics)
        version, = study.versions
        self.assertEqual((version.field_states, version.extractions, version.profile_status), ({}, {}, None))
        self.assertEqual(next(item for item in study.claims if item.origin == "on_demand").tier, "verified")


class CorpusAndIdentityTests(AdapterTestCase):
    def test_unknown_corpus_raises(self):
        seeded = self.seed(scenario("sc19-shortlisted-outside-corpus"))
        with self.assertRaisesRegex(ValueError, "unknown corpus"):
            self.load(seeded, corpus_id="not-a-corpus")

    def test_shortlisted_study_without_a_source_is_a_diagnostic_not_a_row(self):
        loaded = self.load(self.seed(scenario("sc19-shortlisted-outside-corpus")))
        self.assertEqual([item.study_id for item in loaded.studies], ["inside"])
        self.assertIn("shortlisted_outside_corpus:outside", loaded.diagnostics)

    def test_membership_follows_the_requested_snapshot_not_the_latest_one(self):
        seeded = self.seed(scenario("sc13-different-conditions"))
        earlier = stable_key(*seeded.repository().scope, "jetsonbench-pdf")
        loaded = self.load(seeded, corpus_id=earlier)
        self.assertEqual(loaded.document_ids, ("jetsonbench-pdf",))
        self.assertEqual([item.study_id for item in loaded.studies], ["jetsonbench"])
        self.assertIn("shortlisted_outside_corpus:pibench", loaded.diagnostics)

    def test_corpus_document_without_a_committed_source_raises(self):
        seeded = self.seed(scenario("sc19-shortlisted-outside-corpus"))
        with seeded.jobs.write() as db:  # simulate a damaged database
            db.execute("INSERT INTO corpus_snapshots VALUES (?, ?, ?, ?)",
                       (*seeded.repository().scope, "damaged", json.dumps(["inside-pdf", "ghost-pdf"])))
        with self.assertRaisesRegex(ValueError, "no committed source"):
            self.load(seeded, corpus_id="damaged")

    def test_version_mismatch_gives_two_versions_and_engine2_handoff(self):
        loaded = self.load(self.seed(scenario("sc01-version-mismatch")))
        study, = loaded.studies
        scored, acquired = study.versions
        self.assertEqual((scored.version_id, scored.roles), (engine2_version("edgevit-preprint"), ("scored",)))
        self.assertEqual((acquired.version_id, acquired.roles), (engine2_version("edgevit-pub"), ("acquired",)))
        self.assertEqual((scored.kind, scored.peer_reviewed, acquired.kind, acquired.peer_reviewed),
                         ("preprint", None, "published", True))
        handoff = scored.handoff
        self.assertEqual((handoff.version_mismatch, handoff.full_text_availability, handoff.verified_claim_count),
                         (True, "different_version", 0))
        self.assertEqual((handoff.fields["methods"].status, handoff.fields["methods"].evidence_level),
                         ("stated", "abstract"))
        self.assertEqual(scored.screening_status, "screened")
        self.assertEqual(acquired.field_states["methods"].evidence_level, "verified")
        self.assertIsNone(acquired.handoff)
        observation, = study.observations
        self.assertEqual((observation.version_id, observation.field, observation.span.start, observation.span.quote),
                         (scored.version_id, "methods", 45, "knowledge distillation"))

    def test_engine2_keeps_screening_for_a_legacy_verified_field(self):
        study, = self.load(self.seed(scenario("sc04-legacy-supported-verdict"))).studies
        handoff = study.versions[0].handoff
        self.assertEqual(handoff.verified_claim_count, 0)
        self.assertEqual(handoff.fields["methods"].model_dump(exclude_none=True),
                         {"status": "source_limited", "evidence_level": "none", "reason": "screening_not_run"})

    def test_screening_observation_identity_and_states(self):
        study, = self.load(self.seed(scenario("sc12-screening-only"))).studies
        version, = study.versions
        observation, = study.observations
        abstract = "We study energy use of transformers on phones."
        self.assertEqual(observation.span.evidence_id, stable_key(
            "abstract-span", "screened", version.version_id, sha256(abstract.encode()).hexdigest(), 9, 45))
        self.assertEqual(version.screening_states["datasets"].reason, "invalid_abstract_quote")
        self.assertEqual(version.screening_states["methods"].status, "not_stated_in_abstract")
        self.assertEqual((version.profile_status, version.field_states), (None, {}))

    def test_ambiguous_matches_pass_through_as_separate_studies(self):
        loaded = self.load(self.seed(scenario("sc20-ambiguous-match")))
        self.assertEqual([(item.study_id, item.ambiguous_with) for item in loaded.studies],
                         [("amb-a", ("amb-b",)), ("amb-b", ("amb-a",))])

    def test_corpus_study_missing_from_discovery_falls_back_to_its_source(self):
        seeded = self.seed(scenario("sc19-shortlisted-outside-corpus"))
        repo = seeded.repository()
        session_id, job_id = repo.scope
        version = "openalex:stray-v1"
        repo.admit("stray", SEED_CONFIGURATION, 45)
        repo.commit(AcquisitionOutcome(
            session_id=session_id, job_id=job_id, study_id="stray", scored_version_id=version,
            acquired_version_id=version,
            paper_version=PaperVersion(id=version, study_id="stray", kind="preprint", peer_reviewed=False,
                                       providers=(ProviderReference(provider="openalex", work_id="stray-v1"),)),
            document=SourceDocument(id="stray-abs", session_id=session_id, version_id=version,
                                    availability="abstract_only", parsing="not_attempted", abstract="Stray.")))
        loaded = self.load(seeded, corpus_id=stable_key(session_id, job_id, "inside-pdf", "stray-abs"))
        stray = next(item for item in loaded.studies if item.study_id == "stray")
        self.assertEqual((stray.versions[0].title, stray.versions[0].kind, stray.versions[0].peer_reviewed),
                         (None, "preprint", False))
        self.assertIn("title_unavailable:stray", loaded.diagnostics)


class ReadOnlyJobs(JobRepository):
    """Opens the database read-only, so any write statement fails, even one that would change
    nothing (such as `INSERT OR IGNORE` in `AcquisitionRepository.summary()`)."""

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=5,
                                     isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            yield db


class ReadOnlyAndDigestTests(AdapterTestCase):
    def test_loading_succeeds_on_a_read_only_connection(self):
        seeded = self.seed(scenario("sc09-challenged-negative"))
        repo = seeded.repository()
        expected = self.load(seeded)
        repo.jobs = ReadOnlyJobs(seeded.database)
        self.assertEqual(load_comparison_input(repo, corpus_id=seeded.corpus_id,
                                               index_config_key=seeded.index_config_key), expected)
        with self.assertRaises(sqlite3.OperationalError):
            repo.summary()  # proves the connection really rejects writes

    def test_loading_writes_nothing(self):
        seeded = self.seed(scenario("sc08-on-demand-results"))
        seeded.repository()  # the caller's repository constructor may create tables; the adapter may not
        before = (table_counts(seeded.database), file_hash(seeded.database))
        for _ in range(2):
            self.load(seeded)
        self.assertEqual((table_counts(seeded.database), file_hash(seeded.database)), before)

    def test_digest_is_stable_across_loads_and_processes(self):
        seeded = self.seed(scenario("sc09-challenged-negative"))
        first, second = self.load(seeded), self.load(seeded)
        self.assertEqual(first, second)
        script = ("import sys; from pathlib import Path; "
                  "from research_gap.jobs.repository import JobRepository; "
                  "from research_gap.jobs.contracts import JobIds; "
                  "from research_gap.acquisition.repository import AcquisitionRepository; "
                  "from research_gap.comparison.engine2_adapter import load_comparison_input; "
                  "repo = AcquisitionRepository(JobRepository(Path(sys.argv[1])), "
                  "JobIds(session_id=sys.argv[2], job_id=sys.argv[3])); "
                  "print(load_comparison_input(repo, corpus_id=sys.argv[4], "
                  "index_config_key=sys.argv[5]).input_digest)")
        env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONHASHSEED": "random"}
        output = subprocess.run([sys.executable, "-c", script, str(seeded.database), seeded.ids.session_id,
                                 seeded.ids.job_id, seeded.corpus_id, seeded.index_config_key],
                                capture_output=True, text=True, env=env, check=True)
        self.assertEqual(output.stdout.strip(), first.input_digest)

    def test_digest_tracks_inputs_and_configuration(self):
        seeded = self.seed(scenario("sc09-challenged-negative"))
        before = self.load(seeded).input_digest
        self.assertNotEqual(load_comparison_input(seeded.repository(), corpus_id=seeded.corpus_id,
                                                  index_config_key=index_key("other-key")).input_digest, before)
        store = StrategyStore(seeded.repository(), "on_demand", SEED_CONFIGURATION, StrategySettings())
        store.plan("energy-pdf", "evidence-late:result", {
            "study_id": "energy", "version_id": engine2_version("energy-v1"), "request_id": "late",
            "status": "unresolved", "reason": "no_relevant_passage", "field": "problem",
            "index_config_key": seeded.index_config_key})
        after = self.load(seeded)
        self.assertNotEqual(after.input_digest, before)
        self.assertIn("late", [item.claim_id for item in after.studies[0].claims])

    def test_adapter_revision_is_part_of_the_digest(self):
        self.assertEqual(ADAPTER_REVISION, "engine2-adapter-v1")

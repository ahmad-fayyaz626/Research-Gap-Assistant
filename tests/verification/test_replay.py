"""EV-T10: crash at every stage boundary, then resume with fresh objects (P1 to P11).

Each test crashes one run of a job (fixed IDs, so jobs can be compared) and resumes it in fresh
objects on the same database and directories. The resumed result is compared with an uninterrupted run
of the same variant: same final outcomes, tiers, revision IDs, final corpus and attempted studies; model
calls at most one more (the unresolved call) and at most 16; no duplicate rows, and the same row counts.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.rag.store import PassageIndex
from research_gap.verification.contracts import VerificationLimits
from research_gap.verification.reconciler import Reconciler
from research_gap.verification.search import CriticSearch
from research_gap.verification.store import DOCUMENT

from verification import fixtures
from verification.fakes import Crash, RoutedModel, ScriptedCritic
from verification.harness import Engine5Job, pool_observations, record
from verification.test_workflow import CHECK_SENTENCES, run

S1 = "S1-four-outcomes"
# Eight more studies for G1's counter query: 12 hits, 10 selected, two screening batches (P5, P6).
WIDE = {"federated keyword spotting energy microcontroller": {"openalex": [record(f"w{n}") for n in range(8)]}}
# A third screening call per round, so a crashed batch can be retried (the round still fits: 1 + 3 + 2 + 1).
LIMITS = {"s1": VerificationLimits(), "wide": VerificationLimits(max_screen_calls=3, max_checks_per_round=1)}


def model_for(e5: Engine5Job, fail=None, *, strict=True) -> RoutedModel:
    return RoutedModel(e5.critic_settings, ScriptedCritic(fixtures.script(S1), strict=strict), pool_observations(),
                       CHECK_SENTENCES, fail=fail)


def providers_for(e5: Engine5Job, variant: str, **options):
    return e5.providers(extra=WIDE if variant == "wide" else None, **options)


def on_call(kind: str, number: int = 1):
    """A model hook raising `Crash` on the `number`-th call of `kind` (after the reservation)."""
    seen = []

    def fail(seen_kind, sent):
        if seen_kind == kind:
            seen.append(sent)
            if len(seen) == number:
                raise Crash(f"crash in {kind} call {number}")
        return None
    return fail


def raising(*_, **__):
    raise Crash("crash at a stage boundary")


def counts(e5: Engine5Job) -> dict:
    scope = e5.repo.scope
    with e5.job.jobs.connect() as db:
        duplicates = [
            *db.execute("""SELECT study_id, count(*) FROM study_attempts WHERE session_id=? AND job_id=?
                GROUP BY study_id HAVING count(*) > 1""", scope).fetchall(),
            *db.execute("""SELECT document_id, operation, count(*) FROM engine2_strategy_plans
                WHERE session_id=? AND job_id=? AND strategy='verification' GROUP BY 1, 2 HAVING count(*) > 1""",
                        scope).fetchall()]
        return {
            "duplicates": duplicates,
            "study_attempts": db.execute("SELECT count(*) FROM study_attempts WHERE session_id=? AND job_id=?",
                                         scope).fetchone()[0],
            "source_documents": db.execute("SELECT count(*) FROM source_documents WHERE session_id=? AND job_id=?",
                                           scope).fetchone()[0],
            "plans": db.execute("""SELECT count(*) FROM engine2_strategy_plans WHERE session_id=? AND job_id=?
                AND strategy='verification' AND document_id=? AND operation NOT LIKE 'elapsed:%'""",
                                (*scope, DOCUMENT)).fetchone()[0]}


def summary(result) -> dict:
    return {"final": {gap: (item.decision.revision_id, item.decision.outcome, item.evidence_tier, item.reason_codes)
                      for gap, item in result.final.items()},
            "revisions": [item.id for item in result.revisions], "final_corpus_id": result.final_corpus_id,
            "attempted_studies": result.attempted_studies}


class Replay(TestCase):
    baseline: dict = {}

    @classmethod
    def setUpClass(cls):
        for variant in ("s1", "wide"):
            directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
            e5 = Engine5Job(directory, fixed_ids=True)
            result, _, _ = run(e5, model_for(e5), providers=providers_for(e5, variant), limits=LIMITS[variant])
            cls.baseline[variant] = (result, counts(e5))

    def crash_and_resume(self, variant="s1", *, fail=None, patch=None, before=None):
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory, fixed_ids=True)
        limits = LIMITS[variant]
        with self.assertRaises(Crash):
            if patch is not None:
                with patch:
                    run(e5, model_for(e5, fail), providers=providers_for(e5, variant, before=before), limits=limits)
            else:
                run(e5, model_for(e5, fail), providers=providers_for(e5, variant, before=before), limits=limits)
        resumed = Engine5Job.reopen(e5)
        model = model_for(resumed)
        result, _, _ = run(resumed, model, providers=providers_for(resumed, variant), limits=limits)
        expected, expected_counts = self.baseline[variant]
        self.assertEqual(summary(result), summary(expected))
        self.assertLessEqual(result.model_calls, expected.model_calls + 1)
        self.assertLessEqual(result.model_calls, 16)
        found = counts(resumed)
        self.assertEqual(found["duplicates"], [])
        self.assertEqual({key: found[key] for key in ("study_attempts", "source_documents", "plans")},
                         {key: expected_counts[key] for key in ("study_attempts", "source_documents", "plans")})
        again, _, replay_model = run(Engine5Job.reopen(resumed), providers=providers_for(resumed, variant),
                                     limits=limits)
        self.assertEqual((replay_model.log, again.model_dump_json()), ([], result.model_dump_json()))
        return result, model, resumed

    def test_p1_inside_the_plan_call(self):
        result, model, _ = self.crash_and_resume(fail=on_call("plan"))
        self.assertEqual(result.model_calls, self.baseline["s1"][0].model_calls + 1)   # the unresolved attempt
        self.assertEqual(result.unresolved_calls, 1)

    def test_p2_after_the_plan_before_the_search(self):
        result, model, _ = self.crash_and_resume(patch=mock.patch.object(CriticSearch, "run", raising))
        self.assertEqual(model.kinds().count("plan"), 1)     # round 2's plan only; round 1's replays
        self.assertEqual(result.model_calls, self.baseline["s1"][0].model_calls)

    def test_p3_inside_a_provider_search(self):
        def crash(provider, query):
            raise Crash("crash inside a provider search")
        result, _, resumed = self.crash_and_resume(before=crash)
        expected = self.baseline["s1"][0]
        found = {source: item.status for source, item in result.rounds[0].coverage.items()}
        changed = {source for source, item in expected.rounds[0].coverage.items() if found[source] != item.status}
        # Honest coverage: the source whose attempt was interrupted is partial, even though its retry succeeded.
        self.assertEqual([found[source] for source in changed], ["partial"])
        self.assertEqual(result.status, "partial")
        with resumed.job.jobs.connect() as db:
            interrupted = db.execute("""SELECT count(*) FROM discovery_attempts WHERE job_id=?
                AND operation LIKE '["critic"%' AND payload IS NULL""", (resumed.repo.scope[1],)).fetchone()[0]
        self.assertEqual(interrupted, 1)                    # the interrupted attempt is kept and counted

    def test_p4_after_the_selection_before_admission(self):
        self.crash_and_resume(patch=mock.patch("research_gap.verification.workflow.ingest_round", raising))

    def test_p5_after_five_of_ten_admissions(self):
        original, admitted = AcquisitionRepository.admit, []

        def admit(repo, study_id, *args, **kwargs):
            admitted.append(study_id)
            if len(admitted) == 6:
                raise Crash("crash after five admissions")
            return original(repo, study_id, *args, **kwargs)
        result, _, _ = self.crash_and_resume("wide", patch=mock.patch.object(AcquisitionRepository, "admit", admit))
        self.assertEqual(result.rounds[0].new_studies_attempted, 10)

    def test_p6_between_the_screening_batches(self):
        result, model, _ = self.crash_and_resume("wide", fail=on_call("screen", 2))
        self.assertEqual(model.kinds().count("screen"), 2)   # the second batch again, then round 2's batch

    def test_p6_with_the_default_cap_the_crashed_batch_stays_unscreened(self):
        """With 2 screening calls per round, the unresolved call uses the retry's room: the crashed batch is
        not dispatched again, and its studies are attempted but not analysed (reported, never hidden)."""
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory, fixed_ids=True)
        with self.assertRaises(Crash):
            run(e5, model_for(e5, on_call("screen", 2)), providers=providers_for(e5, "wide"))
        resumed = Engine5Job.reopen(e5)
        result, lines, model = run(resumed, model_for(resumed, strict=False), providers=providers_for(resumed, "wide"))
        screen = next(detail for stage, detail in lines if stage == "screen" and detail["round"] == 1)
        self.assertEqual(screen["calls"], 2)
        self.assertEqual(model.kinds().count("screen"), 1)              # round 2's batch only
        self.assertEqual(result.rounds[0].new_studies_attempted, 10)
        self.assertLess(result.rounds[0].new_studies_analyzed, 10)
        self.assertLessEqual(result.model_calls, 16)
        self.assertEqual(counts(resumed)["duplicates"], [])

    def test_p7_after_commit_before_indexing(self):
        self.crash_and_resume(patch=mock.patch.object(PassageIndex, "index", raising))

    def test_p8_during_a_check(self):
        """The crash consumes the check's second and last call (read settled, verify unresolved). On resume
        the check replays within its 2 calls and makes no third call, so it ends unverified and N1's energy
        finding stays out of the brief. G1's scripted reject loses its only (verified) citation, so G1 is
        not rejected: an outcome that legitimately differs from the uninterrupted run."""
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory, fixed_ids=True)
        with self.assertRaises(Crash):
            run(e5, model_for(e5, on_call("verify")), providers=providers_for(e5, "s1"))
        resumed = Engine5Job.reopen(e5)
        result, _, model = run(resumed, model_for(resumed, strict=False), providers=providers_for(resumed, "s1"))
        check = result.rounds[0].checks[0]
        self.assertEqual(check.calls, 2)
        self.assertNotEqual(check.status, "verified")
        self.assertNotIn("read", model.kinds())
        self.assertNotIn("verify", model.kinds())
        self.assertLessEqual(result.model_calls, self.baseline["s1"][0].model_calls + 1)
        self.assertEqual(counts(resumed)["duplicates"], [])
        self.assertNotEqual(result.final["gap-G1"].decision.outcome, "reject")
        self.assertNotIn("verified", {item.evidence_tier for item in result.decisions})

    def test_p9_after_the_reassessment_before_its_write(self):
        result, model, _ = self.crash_and_resume(patch=mock.patch.object(Reconciler, "apply_reassess", raising))
        self.assertEqual(result.model_calls, self.baseline["s1"][0].model_calls)
        self.assertEqual(model.kinds().count("reassess"), 1)   # round 2's; round 1's reply replays

    def test_p10_after_round_one_before_round_two(self):
        result, model, _ = self.crash_and_resume(patch=mock.patch.object(Reconciler, "next_round", raising))
        self.assertEqual(model.kinds(), ["plan", "screen", "reassess"])     # round 2 only

    def test_p11_during_finalize(self):
        original = Reconciler.finalize

        def finalize(self, *args, **kwargs):
            original(self, *args, **kwargs)
            raise Crash("crash after the final decisions were written")
        result, model, resumed = self.crash_and_resume(patch=mock.patch.object(Reconciler, "finalize", finalize))
        self.assertEqual(model.log, [])
        with resumed.job.jobs.connect() as db:
            stored = db.execute("""SELECT count(*) FROM engine2_strategy_plans WHERE strategy='verification'
                AND document_id=? AND (operation='final' OR operation LIKE 'result:%')""", (DOCUMENT,)).fetchone()[0]
        self.assertEqual(stored, 2)

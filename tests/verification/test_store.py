"""EV-T03: the fast-path loader and the Engine 5 ledger."""

import json
import os
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from research_gap.acquisition.repository import AcquisitionRepository, stable_key
from research_gap.jobs.worker import worker_slot
from research_gap.understanding.strategy_contracts import StrategySettings
from research_gap.understanding.strategy_store import StrategyStore
from research_gap.verification import store
from research_gap.verification.store import VerificationLedger, load_fast_path

from verification import fixtures

MODEL = "fixture-model"


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def run_rows(job):
    with job.jobs.connect() as db:
        return db.execute("SELECT strategy FROM engine2_strategy_runs WHERE session_id=? AND job_id=?",
                          job.repo.scope).fetchall()


def add_call(job, strategy, status, reply=None):
    with job.jobs.write() as db:
        db.execute("INSERT OR IGNORE INTO engine2_strategy_runs VALUES (?, ?, ?, 'test-config', 0, NULL)",
                   (*job.repo.scope, strategy))
        db.execute("""INSERT INTO engine2_strategy_calls(session_id, job_id, strategy, document_id, operation_id,
            evidence_ids, input_reserved, output_reserved, cost_reserved, status, reply, elapsed)
            VALUES (?, ?, ?, 'doc', 'op:1', '[]', 100, 50, NULL, ?, ?, 1.0)""",
                   (*job.repo.scope, strategy, status, json.dumps(reply) if reply else None))


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.job = fixtures.seed_job(Path(self.directory.name))

    def tearDown(self):
        self.directory.cleanup()

    def test_loads_both_results_without_a_model_or_new_run_row(self):  # T03-1
        before = run_rows(self.job)
        with mock.patch.dict(os.environ, {}, clear=True):
            loaded = load_fast_path(self.job.repo)
        self.assertEqual(loaded.decision, self.job.decision)
        self.assertEqual(loaded.gaps, self.job.gaps)
        self.assertEqual(loaded.idea, self.job.idea)
        self.assertTrue(loaded.gaps_key.startswith("result:"))
        self.assertTrue(loaded.settings_fingerprint)
        self.assertEqual(run_rows(self.job), before)

    def test_missing_gaps_result_asks_for_the_fast_path(self):  # T03-2
        with self.job.jobs.write() as db:
            db.execute("DELETE FROM engine2_strategy_plans WHERE strategy='gap_discovery'")
        with self.assertRaisesRegex(ValueError, "run the fast path first"):
            load_fast_path(self.job.repo)

    def test_chooses_the_gaps_result_of_the_decision_snapshot(self):  # T03-3
        other = self.job.gaps.model_copy(update={"snapshot_id": "other-snapshot"})
        with worker_slot(self.job.jobs.path):
            StrategyStore(self.job.repo, "gap_discovery", fixtures.FIXTURE_CONFIGURATION, StrategySettings()).plan(
                "@gaps", "result:" + stable_key(self.job.idea, "other-snapshot"), other.model_dump(mode="json"))
        self.assertEqual(load_fast_path(self.job.repo).gaps.snapshot_id, self.job.decision.final_snapshot_id)
        with self.job.jobs.write() as db:
            db.execute("DELETE FROM engine2_strategy_plans WHERE strategy='gap_discovery' AND operation=?",
                       ("result:" + stable_key(self.job.idea, self.job.gaps.snapshot_id),))
        with self.assertRaisesRegex(ValueError, "no single stored gap result matches"):
            load_fast_path(self.job.repo)

    def test_gaps_rebuilt_after_limitation_reads_are_found_by_the_decision_key(self):  # T03-12
        """Live jobs: the gaps stage reads limitations and rebuilds, so its snapshot is a later one, stored
        under the key of the decision's final snapshot (as `gaps/literature.py` writes it)."""
        later = self.job.gaps.model_copy(update={"snapshot_id": "snapshot-after-limitation-reads"})
        with self.job.jobs.write() as db:
            db.execute("DELETE FROM engine2_strategy_plans WHERE strategy='gap_discovery'")
        with worker_slot(self.job.jobs.path):
            StrategyStore(self.job.repo, "gap_discovery", fixtures.FIXTURE_CONFIGURATION, StrategySettings()).plan(
                "@gaps", "result:" + stable_key(self.job.idea, self.job.decision.final_snapshot_id),
                later.model_dump(mode="json"))
        loaded = load_fast_path(self.job.repo)
        self.assertEqual(loaded.gaps, later)
        self.assertEqual(loaded.gaps_key, "result:" + stable_key(self.job.idea, self.job.decision.final_snapshot_id))

    def test_never_reads_another_jobs_results(self):  # T03-4
        from research_gap.jobs.contracts import SubmitResearch
        ids = self.job.jobs.submit(SubmitResearch(idea="another idea"))
        other = AcquisitionRepository(self.job.jobs, ids)
        with self.assertRaisesRegex(ValueError, "run the fast path first"):
            load_fast_path(other)

    def test_returns_the_stored_discovery_filters(self):  # T03-11
        with self.job.jobs.connect() as db:
            stored = json.loads(db.execute("SELECT request FROM discovery_runs WHERE job_id=?",
                                           (self.job.ids.job_id,)).fetchone()[0])
        request = load_fast_path(self.job.repo).request
        self.assertEqual(str(request.session.date_from), stored["session"]["date_from"])
        self.assertEqual(request.session.date_to, stored["session"]["date_to"])
        self.assertEqual(request.session.language, stored["session"]["language"])
        self.assertEqual((str(request.session.date_from), request.language), ("2020-01-01", "en"))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.job = fixtures.seed_job(Path(self.directory.name))
        self.clock = Clock()

    def tearDown(self):
        self.directory.cleanup()

    def ledger(self, settings=None):
        return VerificationLedger(self.job.repo, MODEL, settings or StrategySettings(), clock=self.clock)

    def test_put_keeps_the_first_payload(self):  # T03-5
        ledger = self.ledger()
        self.assertEqual(ledger.put("@verification", "plan:1", {"value": 1}), {"value": 1})
        self.assertEqual(ledger.put("@verification", "plan:1", {"value": 2}), {"value": 1})
        self.assertEqual(ledger.get("@verification", "plan:1"), {"value": 1})

    def test_put_many_is_one_transaction(self):  # T03-6
        ledger = self.ledger()

        class Broken(Exception):
            pass

        entries = [("@verification", "a", {"n": 1}), ("@verification", "b", {"n": 2}),
                   ("@verification", "c", {"n": object()})]   # the third row cannot be encoded
        with self.assertRaises(TypeError):
            ledger.put_many(entries)
        self.assertEqual(ledger.entries("@verification"), {})
        # A failure raised inside the transaction, after two rows were inserted, also rolls back.
        original = ledger.repo.jobs.write

        @contextmanager
        def failing_write():
            with original() as db:
                class Wrapper:
                    def __init__(self, inner):
                        self.inner = inner

                    def executemany(self, sql, rows):
                        rows = list(rows)
                        self.inner.executemany(sql, rows[:2])
                        raise Broken("injected on the third row")

                    def __getattr__(self, name):
                        return getattr(self.inner, name)
                yield Wrapper(db)
        with mock.patch.object(ledger.repo.jobs, "write", failing_write):
            with self.assertRaises(Broken):
                ledger.put_many([("@verification", "a", {"n": 1}), ("@verification", "b", {"n": 2}),
                                 ("@verification", "c", {"n": 3})])
        self.assertEqual(ledger.entries("@verification"), {})
        self.assertEqual(ledger.put_many(entries[:2]), [{"n": 1}, {"n": 2}])

    def test_counts_only_engine5_calls_including_pending(self):  # T03-7
        ledger = self.ledger()
        add_call(self.job, "verification", "settled",
                 {"content": "{}", "served_model": "m", "input_tokens": 10, "output_tokens": 5})
        add_call(self.job, "verification_screening", "failed",
                 {"content": "", "error": "invalid_output", "input_tokens": 7, "output_tokens": 3})
        add_call(self.job, "verification_on_demand", "pending")
        add_call(self.job, "on_demand", "settled", {"content": "{}", "input_tokens": 1, "output_tokens": 1})
        add_call(self.job, "decision", "settled", {"content": "{}", "input_tokens": 1, "output_tokens": 1})
        self.assertEqual(ledger.calls_used(), 3)
        usage = ledger.usage()
        self.assertEqual((usage.calls, usage.input_tokens, usage.output_tokens, usage.unresolved_calls),
                         (3, 10 + 7 + 100, 5 + 3 + 50, 1))

    def test_count_survives_a_restart_and_unresolved_rows_still_count(self):  # T03-8
        self.ledger()
        add_call(self.job, "verification", "settled",
                 {"content": "{}", "served_model": "m", "input_tokens": 10, "output_tokens": 5})
        add_call(self.job, "verification", "pending")
        jobs = type(self.job.jobs)(self.job.jobs.path)
        repo = AcquisitionRepository(jobs, self.job.ids)
        reopened = VerificationLedger(repo, MODEL, StrategySettings(), clock=self.clock)
        with jobs.connect() as db:
            statuses = sorted(row[0] for row in db.execute(
                "SELECT status FROM engine2_strategy_calls WHERE strategy='verification'"))
        self.assertEqual(statuses, ["settled", "unresolved"])
        self.assertEqual(reopened.calls_used(), 2)
        self.assertEqual(reopened.usage().unresolved_calls, 1)

    def test_elapsed_is_persisted_across_invocations(self):  # T03-9
        first = self.ledger()
        self.clock.now += 30
        first.record_stage("plan", 1, 30)
        self.clock.now += 40
        first.record_stage("search", 1, 40)
        self.assertEqual(first.elapsed(), 70)        # not double counted within one invocation
        second = self.ledger()
        self.clock.now += 5
        self.assertEqual(second.elapsed(), 75)
        second.record_stage("plan", 1, 99)          # a replayed stage keeps its first value
        self.assertEqual(second.recorded_seconds(), 70)
        self.assertEqual(second.elapsed(), 75)

    def test_other_settings_refuse_to_resume(self):  # T03-10
        self.ledger()
        with self.assertRaisesRegex(ValueError, "resume with the same strategy configuration"):
            self.ledger(StrategySettings(output_tokens=999))

    def test_configuration_matches_structured_call(self):  # T03-10 (as built)
        settings = StrategySettings()
        ledger = self.ledger(settings)
        self.assertEqual(ledger.configuration, stable_key(store.REVISION, MODEL, settings.model_dump_json()))


if __name__ == "__main__":
    unittest.main()

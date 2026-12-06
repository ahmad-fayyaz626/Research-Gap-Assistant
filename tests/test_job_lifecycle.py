import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fastapi.testclient import TestClient

from research_gap.jobs.api import create_app
from research_gap.jobs.contracts import FixtureResult, JobIds, SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.jobs.worker import FixtureWorker, WorkerBusy, fixture_result, worker_slot

FIXTURE = Path(__file__).resolve().parents[1] / "evaluation/datasets/edge-latency-v1.json"


class LocalJobTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "research.sqlite3"
        self.repository = JobRepository(self.database)
        self.repository.initialize()
        self.client = self.enterContext(TestClient(create_app(self.database)))
        self.request = SubmitResearch(idea="Edge inference")

    def test_invalid_submission_creates_no_job(self):
        for request in (
            {"idea": " "},
            {"idea": "Edge inference", "date_from": "2026-01-01", "date_to": "2025-01-01"},
        ):
            with self.subTest(request=request):
                self.assertEqual(self.client.post("/research/jobs", json=request).status_code, 422)
        self.assertIsNone(self.repository.claim())

    def test_submission_is_atomic(self):
        with self.repository.connect() as db:
            db.executescript("""
                CREATE TRIGGER reject_job BEFORE INSERT ON jobs
                BEGIN SELECT RAISE(ABORT, 'test failure'); END;
                """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.submit(self.request)
        with self.repository.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)

    def test_session_and_job_must_match(self):
        first = self.repository.submit(self.request)
        second = self.repository.submit(self.request)
        response = self.client.get(f"/research/sessions/{first.session_id}/jobs/{second.job_id}")
        self.assertEqual(response.status_code, 404)
        self.assertIsNone(self.repository.output(
            JobIds(session_id=first.session_id, job_id=second.job_id), 1
        ))

    def test_queued_jobs_are_claimed_in_order_and_running_job_resumes_first(self):
        first = self.repository.submit(self.request)
        second = self.repository.submit(self.request)
        self.assertEqual(self.repository.claim().job_id, first.job_id)
        self.assertEqual(self.repository.claim().job_id, first.job_id)
        self.repository.fail(first, "Test terminal failure")
        self.assertEqual(self.repository.claim().job_id, second.job_id)

    def test_checkpoint_cannot_skip_or_change_a_committed_result(self):
        ids = self.repository.submit(self.request)
        self.repository.claim()
        result = fixture_result(FIXTURE)
        with self.assertRaisesRegex(ValueError, "only the next step"):
            self.repository.commit(ids, 2, result)
        self.repository.commit(ids, 1, result)
        self.repository.commit(ids, 1, result)
        different = FixtureResult(fixture_id="other", study_ids=("other-study",))
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.repository.commit(ids, 1, different)
        self.assertEqual(self.repository.output(ids, 1), result)
        self.assertEqual(self.repository.view(ids).completed_steps, 1)

    def test_checkpoint_rolls_back_when_job_progress_write_fails(self):
        ids = self.repository.submit(self.request)
        self.repository.claim()
        with self.repository.connect() as db:
            db.executescript("""
                CREATE TRIGGER reject_progress BEFORE UPDATE OF checkpoint ON jobs
                BEGIN SELECT RAISE(ABORT, 'test progress failure'); END;
                """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.commit(ids, 1, fixture_result(FIXTURE))
        self.assertIsNone(self.repository.output(ids, 1))
        self.assertEqual(self.repository.view(ids).completed_steps, 0)

    def test_worker_without_jobs_returns_without_processing(self):
        self.assertFalse(FixtureWorker(self.repository, FIXTURE).run_next())

    def test_worker_does_not_claim_while_another_holds_slot(self):
        ids = self.repository.submit(self.request)
        with worker_slot(self.database):
            with self.assertRaises(WorkerBusy):
                FixtureWorker(self.repository, FIXTURE).run_next()
        self.assertEqual(self.repository.view(ids).status, "queued")

    def test_missing_fixture_yields_safe_error(self):
        ids = self.repository.submit(self.request)
        worker = FixtureWorker(self.repository, self.database.with_name("missing.json"))
        self.assertTrue(worker.run_next())
        job = self.repository.view(ids)
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.error, "The local research fixture could not be loaded.")
        self.assertEqual(job.completed_steps, 0)
        self.assertIsNone(job.result)

    def test_submit_poll_interrupt_resume_end_to_end(self):
        response = self.client.post("/research/jobs", json={"idea": "Edge inference"})
        self.assertEqual(response.status_code, 202)
        location = response.headers["Location"]
        ids = JobIds.model_validate(response.json())
        self.assertEqual(self.client.get(location).json()["status"], "queued")
        next_job = self.repository.submit(self.request)

        # Pause the real worker immediately after the first database commit.
        script = """
import sys
from pathlib import Path
from time import sleep
from research_gap.jobs.repository import JobRepository
from research_gap.jobs.worker import FixtureWorker

class PausingRepository(JobRepository):
    def commit(self, ids, step, output):
        super().commit(ids, step, output)
        if step == 1:
            sleep(30)

FixtureWorker(PausingRepository(Path(sys.argv[1])), Path(sys.argv[2])).run_next()
"""
        worker = subprocess.Popen([sys.executable, "-c", script, str(self.database), str(FIXTURE)])
        command = [
            sys.executable, "-m", "research_gap.jobs.worker",
            "--database", str(self.database), "--fixture", str(FIXTURE), "--once",
        ]
        try:
            deadline = monotonic() + 10
            while monotonic() < deadline:
                job = self.client.get(location).json()
                if job["completed_steps"] == 1 or worker.poll() is not None:
                    break
                sleep(0.05)
            self.assertEqual((job["status"], job["completed_steps"]), ("running", 1))
            self.assertEqual(job["selected_studies"], 2)
            competing = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(competing.returncode, 2)
            self.assertIn("worker is already active", competing.stderr)
            self.assertEqual(self.repository.view(next_job).status, "queued")
        finally:
            worker.kill()
            worker.wait(timeout=10)

        # The restarted worker must reuse the saved result without reopening the fixture.
        recovery_command = command.copy()
        recovery_command[-2] = str(self.database.with_name("missing.json"))
        subprocess.run(recovery_command, check=True, timeout=10)
        completed = self.client.get(location).json()
        self.assertEqual((completed["status"], completed["completed_steps"]), ("completed", 2))
        self.assertEqual(completed["coverage"], "fixture_only")
        self.assertEqual(completed["result"]["study_ids"], ["benchmark", "desktop"])
        self.assertEqual(completed["selected_studies"], 2)
        self.assertEqual(self.repository.view(next_job).status, "queued")
        with self.repository.connect() as db:
            rows = db.execute(
                "SELECT step FROM checkpoints WHERE job_id = ? ORDER BY step", (ids.job_id,)
            )
            self.assertEqual([row["step"] for row in rows], [1, 2])
        subprocess.run(command, check=True, timeout=10)
        self.assertEqual(self.repository.view(next_job).status, "completed")
        self.assertEqual(self.client.get(location).json(), completed)


if __name__ == "__main__":
    unittest.main()

"""Local API acceptance. CLI boundaries are replaced, never the job store."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, mock, skipUnless

from fastapi.testclient import TestClient

from research_gap.dashboard.__main__ import create_app
from research_gap.dashboard.runs import Run, Workspace
from research_gap.discovery.contracts import DiscoveryRequest, DiscoveryResult, RankedStudy, Record
from research_gap.discovery.repository import Journal


def discovery(run, ask=False):
    run.repo.claim()
    session = run.repo.session(run.ids)
    journal = Journal(run.repo, run.ids, DiscoveryRequest(session=session, job_id=run.ids.job_id))
    paper = Record(source="core", work_id="1", title="<script>alert(1)</script>",
                   abstract="A sample abstract.", locations=("javascript:alert(1)",))
    selected = RankedStudy(id="one", rank=1, score=1, fields=("title",), versions=(paper,),
                           scored_version_id=paper.version_id)
    journal.publish(DiscoveryResult(**run.ids.model_dump(), idea=session.idea,
                    status="clarification" if ask else "partial", selected=() if ask else (selected,),
                    question="Which dataset?" if ask else None, coverage={}, shortfall=24,
                    stop_reason="test", ranker="fixture", model="fixture", provider_calls=1,
                    model_calls=0, model_tokens=0, unresolved_calls=0, elapsed_seconds=1))


@skipUnless(Path("frontend/dist/index.html").is_file(), "Build frontend first")
class DashboardTests(TestCase):
    def setUp(self):
        self.workspace = Workspace(Path(self.enterContext(TemporaryDirectory())))
        self.client = self.enterContext(TestClient(create_app(self.workspace)))
        self.addCleanup(self.workspace.pool.shutdown)

    def submit(self):
        result = self.client.post("/research/jobs", json={"idea": "test question"})
        self.assertEqual(result.status_code, 202)
        ids = result.json()
        return "/research/sessions/{session_id}/jobs/{job_id}".format(**ids)

    def finish(self):
        self.workspace.pool.submit(lambda: None).result(timeout=10)

    def test_validation_and_origin(self):
        for idea in [{"idea": " "}, {"idea": "test", "date_from": "2025-02-01", "date_to": "2024-01-01"}]:
            self.assertEqual(self.client.post("/research/jobs", json=idea).status_code, 422)
        self.assertEqual(self.client.post("/research/jobs", json={"idea":"test"},
                                          headers={"Origin":"https://other.invalid"}).status_code, 403)

    def test_resume_and_isolation(self):
        calls = []
        def invoke(run, name, *args):
            calls.append(name)
            if name == "discovery":
                discovery(run, ask=len(calls) == 1)
            elif name == "gaps":
                self.assertEqual(args[-1][-8:], ["--screened", "15", "--full-text-target", "8",
                                                 "--full-text-tries", "15", "--parallel-downloads", "--targeted-checks"])
                if calls.count("gaps") == 1:
                    raise OSError()
                (run.folder / "gaps.json").write_text(json.dumps({
                    **run.ids.model_dump(), "gaps":{"candidates":[{}]}}))
            else:
                self.assertEqual(args[-1][-1], "--targeted-checks")
                (run.folder / "verify.json").write_text(json.dumps({**run.ids.model_dump(), "status":"partial"}))

        with mock.patch.object(Run, "invoke", invoke):
            path = self.submit()
            self.finish()
            self.assertEqual(self.client.get(path).json()["question"], "Which dataset?")
            self.assertEqual(self.client.get(path.replace("sessions/", "sessions/bad")).status_code, 404)
            self.assertEqual(self.client.post(path+"/clarification", json={"answer":"example"}).status_code, 202)
            self.finish()
            self.assertEqual(self.client.get(path).json()["status"], "failed")
            self.assertEqual(self.client.post(path+"/resume", json={}).status_code, 202)
            self.finish()
            self.assertEqual(self.client.get(path).json()["status"], "completed")
            self.assertEqual(self.client.get(path+"/report").json()["verify"]["status"], "partial")
            self.assertEqual(calls, ["discovery", "discovery", "gaps", "gaps", "verify"])

    def test_one_worker_and_no_candidates(self):
        gate = Event()
        def invoke(run, name, *args):
            if name == "discovery":
                gate.wait(5)
                discovery(run)
            elif name == "gaps":
                (run.folder/"gaps.json").write_text(json.dumps({**run.ids.model_dump(),"gaps":{"candidates":[]}}))
            else:
                raise AssertionError("Empty results should skip verification")
        with mock.patch.object(Run,"invoke",invoke):
            first, second = self.submit(), self.submit()
            self.assertEqual(self.client.get(second).json()["status"], "queued")
            gate.set()
            self.finish()
            for path in (first,second):
                self.assertEqual(self.client.get(path).json()["status"], "completed")
                self.assertEqual(self.client.get(path+"/passages/missing").status_code, 404)

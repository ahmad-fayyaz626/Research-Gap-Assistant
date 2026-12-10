"""Kill an Engine 2 caller with a reserved dispatch and replay its rate window."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.jobs.contracts import JobIds, SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.understanding.field_profiles import WireSizeBound, field_settings
from research_gap.understanding.strategy_contracts import InferenceReply
from research_gap.understanding.strategy_model import OmniRouteExtraction, complete_reserved
from research_gap.understanding.strategy_store import StrategyStore


def worker(path, ids, phase):
    repo = AcquisitionRepository(JobRepository(Path(path)), JobIds.model_validate_json(ids))
    settings = field_settings(job_calls=20, timeout=55)
    store = StrategyStore(repo, "on_demand", "restart-test", settings)
    clock = [1000.0 if phase == "first" else 1000.0 + 5 * 62 / 6]
    sent = []
    gateway = SimpleNamespace(models=(settings.model,), identity="offline", chat=lambda *_: sent.append(clock[0]))
    adapter = OmniRouteExtraction(gateway, settings, WireSizeBound(), qualified=True)
    with patch("research_gap.understanding.strategy_model.time", lambda: clock[0]), patch(
        "research_gap.understanding.strategy_model.monotonic", lambda: clock[0]
    ), patch("research_gap.understanding.strategy_model.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)), patch.object(
        adapter, "_reply", return_value=InferenceReply(input_tokens=1, output_tokens=1)
    ):
        for i in (range(6) if phase == "first" else range(6, 9)):
            attempt = store.reserve("doc", f"request:{i}", (), 4000, 20)
            assert attempt is not None
            reply = complete_reserved(adapter, store, attempt, {}, 55)
            if i != 5:
                store.settle(attempt, reply, 0, retryable=False)
    usage = store.usage()
    print(json.dumps(dict(sent=sent, unresolved=usage.unresolved_calls, charged=usage.calls)), flush=True)
    if phase == "first":
        sys.stdin.read()


class DispatchRestartTests(TestCase):
    def test_kill_and_immediate_restart_keeps_in_flight_in_rolling_window(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            db = JobRepository(Path(directory) / "jobs.sqlite")
            db.initialize()
            ids = db.submit(SubmitResearch(idea="rate test"))
            command = [sys.executable, __file__, str(db.path), ids.model_dump_json()]
            with subprocess.Popen([*command, "first"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
                try:
                    before = json.loads(child.stdout.readline())
                finally:
                    child.kill()
                    child.wait(timeout=10)
            after = json.loads(subprocess.check_output([*command, "restart"], text=True, timeout=15))
            sent = before["sent"] + after["sent"]
            self.assertEqual(len(sent), 9)
            self.assertTrue(all(b - a >= 60 for a, b in zip(sent, sent[6:])))
            self.assertEqual((after["unresolved"], after["charged"]), (1, 9))

    def test_legacy_reservation_gets_one_fence_across_strategy_boundaries(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            jobs = JobRepository(Path(directory) / "jobs.sqlite")
            jobs.initialize()
            repo = AcquisitionRepository(jobs, jobs.submit(SubmitResearch(idea="rate test")))
            settings = field_settings(job_calls=20)
            old = StrategyStore(repo, "C", "old", settings)
            attempt = old.reserve("doc", "old-request", (), 4000, 20)
            self.assertIsNotNone(attempt)
            active = StrategyStore(repo, "on_demand", "new", settings)
            gateway = SimpleNamespace(models=(settings.model,), identity="offline")
            adapter = OmniRouteExtraction(gateway, settings, WireSizeBound(), qualified=True)
            with patch("research_gap.understanding.strategy_model.time", return_value=1000.0):
                adapter._restore_dispatches(active, -1, 6)
            self.assertEqual(active.plan("", f"rate-legacy:{attempt}"), 1000.0)
            replacement = OmniRouteExtraction(gateway, settings, WireSizeBound(), qualified=True)
            with patch("research_gap.understanding.strategy_model.time", return_value=1063.0):
                replacement._restore_dispatches(active, -1, 6)
            self.assertFalse(replacement._dispatches)


if __name__ == "__main__":
    worker(*sys.argv[1:])

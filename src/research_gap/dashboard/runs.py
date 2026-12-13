"""Local job directories and one serial queue for the existing engine entry points."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import RLock
from time import time
from uuid import uuid4

from ..jobs.contracts import JobIds
from ..jobs.repository import JobRepository
from ..jobs.worker import worker_slot


def load(path):
    if path.exists() and path.stat().st_size:
        return json.loads(path.read_bytes())
    return {}


class Run:
    def __init__(self, folder, archive=False):
        self.folder = folder
        self.archive = archive
        self.repo = JobRepository(folder / "jobs.sqlite3")
        with self.repo.connect() as db:
            row = db.execute("SELECT id, session_id FROM jobs").fetchall()
            if len(row) != 1:
                raise ValueError("Expected an isolated job")
            self.ids = JobIds(job_id=row[0][0], session_id=row[0][1])
        self.idea = self.repo.session(self.ids).idea
        self.lock = RLock()
        self.file = folder / "dashboard.json"
        self.state = load(self.file)
        if archive:
            seconds = load(folder / "timing.json").get("total", 0)
            extra = folder / "verify-seconds.txt"
            if extra.exists():
                seconds += float(extra.read_text())
            self.state = dict(status="completed", stage="finished", elapsed=seconds,
                              milestone=folder.name.partition("-")[0].upper(),
                              created=(folder / "timing.json").stat().st_mtime - seconds)
        elif self.state.get("status") in ("queued", "running"):
            self.update(status="interrupted")

    def update(self, **values):
        with self.lock:
            state = {**self.state, **values}
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(state))
            tmp.replace(self.file)
            self.state = state

    def summary(self):
        state = self.state
        elapsed = state.get("elapsed", 0)
        if state["status"] == "running":
            elapsed += time() - state["started"]
        return {**self.ids.model_dump(), **state, "idea": self.idea, "archive": self.archive,
                "elapsed": round(elapsed, 1)}

    def result(self, name):
        value = load(self.folder / (name + ".json"))
        if not value and self.archive and name == "gaps":
            value = load(self.folder / "replay.json")
        if value and (value["session_id"], value["job_id"]) != (self.ids.session_id, self.ids.job_id):
            raise ValueError("Mismatched results")
        return value

    def invoke(self, name, module, options):
        self.update(stage=name)
        out = self.folder / (name + ".pending")
        with out.open("wb") as stream, (self.folder / (name + ".log")).open("wb") as log:
            subprocess.run([sys.executable, "-m", "research_gap." + module,
                            "--database", str(self.repo.path), *options],
                           stdout=stream, stderr=log, check=True, stdin=subprocess.DEVNULL)
        if name != "discovery":
            if not load(out):
                raise ValueError("Missing stage result")
            out.replace(self.folder / (name + ".json"))

    def execute(self):
        self.update(status="running", started=time())
        status = "failed"
        try:
            with worker_slot(self.folder.parent / "dashboard"):
                job = self.repo.view(self.ids)
                if job.status in ("queued", "running"):
                    self.invoke("discovery", "jobs.worker", ["--discover", "--once", "--target", "25"])
                    job = self.repo.view(self.ids)
                if job.status != "completed":
                    status = "awaiting_clarification" if job.status == "awaiting_clarification" else "failed"
                    return
                args = ["--session-id", self.ids.session_id, "--job-id", self.ids.job_id,
                        "--storage", str(self.folder / "sources"), "--vector-path", str(self.folder / "vectors")]
                if not self.result("gaps"):
                    profile = self.state.get("acquisition_profile")
                    extra = ["--screened", "15", "--full-text-target", "8", "--full-text-tries", "15",
                             "--parallel-downloads"] if profile in {"coverage-v1", "coverage-v2"} else []
                    if profile == "coverage-v2":
                        extra.append("--targeted-checks")
                    self.invoke("gaps", "gaps", args + extra)
                if (self.result("gaps").get("gaps") or {}).get("candidates") and not self.result("verify"):
                    extra = ["--targeted-checks"] if self.state.get("acquisition_profile") == "coverage-v2" else []
                    self.invoke("verify", "verification", args + extra)
                self.update(stage="finished")
                status = "completed"
        except (OSError, subprocess.SubprocessError, ValueError, sqlite3.Error):
            status = "failed"
        finally:
            self.update(elapsed=self.summary()["elapsed"], status=status)


class Workspace:
    def __init__(self, root: Path, archives=()):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dashboard")
        self.lock = RLock()
        self.runs = {}
        for folder in [*archives, *[p.parent for p in root.glob("*/dashboard.json")]]:
            if (folder / "jobs.sqlite3").is_file() and (folder not in archives or (folder / "timing.json").is_file()):
                run = Run(folder, folder in archives)
                self.runs[run.ids.job_id] = run

    def submit(self, request):
        folder = self.root / uuid4().hex
        repo = JobRepository(folder / "jobs.sqlite3")
        repo.initialize()
        ids = repo.submit(request)
        run = Run(folder)
        run.update(status="queued", stage="discovery", created=time(), elapsed=0,
                   acquisition_profile="coverage-v2")
        with self.lock:
            self.runs[ids.job_id] = run
            self.pool.submit(run.execute)
        return ids

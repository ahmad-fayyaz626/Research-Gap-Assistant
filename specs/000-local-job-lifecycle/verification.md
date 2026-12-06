# Milestone 2 — Verification and handoff

**Result:** Local checks passed. Team review is pending before Milestone 3.

## Run the checks

From the repository root in PowerShell:

```powershell
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

The dependency installation is only needed in a fresh environment. With the dependencies already installed, you can instead set `$env:PYTHONPATH = (Resolve-Path src).Path` and run the tests directly. The tests use local fixture data and need no provider credentials.

All **19 tests passed** on Python 3.14.3, including 10 new tests for Milestone 2:

| Boundary | Evidence |
| --- | --- |
| API | Invalid ideas or dates create no job. Mismatched session and job IDs return 404. A valid request returns 202 and a polling location. |
| SQLite | A failed job insert rolls back its session insert. A failed progress update rolls back its checkpoint. An identical checkpoint replay is harmless, and a skipped step or conflicting rewrite is rejected. |
| Worker | A running job resumes before the next queued job. A competing worker cannot claim it. An empty queue has nothing to run, and a missing fixture produces a safe error. |
| End to end | Submitted through FastAPI and observed queued, running, and completed status. Killed a separate worker after the first commit. The replacement worker reused saved results even with no fixture file available. There were two unique studies and exactly one row per checkpoint. A second queued job ran only after recovery completed. |

A separate localhost HTTP smoke run using Uvicorn and the worker command also passed. The response went from 202 Accepted to queued to completed with two unique fixture studies.

## Try the same flow

In terminal 1, start the local API:

```powershell
python -m research_gap.jobs.api --database .local/research.sqlite3
```

In terminal 2, submit a job, poll, run the worker once, then poll again:

```powershell
$base = 'http://127.0.0.1:8000'
$ids = Invoke-RestMethod -Method Post -Uri "$base/research/jobs" -ContentType 'application/json' -Body '{"idea":"Edge inference latency"}'
$poll = "$base/research/sessions/$($ids.session_id)/jobs/$($ids.job_id)"
Invoke-RestMethod -Uri $poll
python -m research_gap.jobs.worker --database .local/research.sqlite3 --fixture evaluation/datasets/edge-latency-v1.json --once
Invoke-RestMethod -Uri $poll
```

Omit `--once` to leave the worker polling for jobs. Both processes must use the same local database path. The API binds to localhost. The session ID scopes access within the local app.

## Engineering choices

- **Return IDs first.** The API can respond once PowerShell or a future browser has somewhere to poll. Long-running research belongs in the worker.
- **Commit output and progress together.** A crash may cause an uncommitted step to run again. A committed step already has its output and is reused. The test proves this with a real worker process exit.
- **Count study IDs.** The fixture's preprint and publication are two versions of one study. Counting unique IDs makes the count independent of how many records arrived or how many times a step ran.
- **Separate pipeline stages from transport.** The API handles requests, the repository handles persistence, and the worker handles execution. Milestone 3 can plug in discovery without rewriting the submit and poll routes. Its own stages will need separate checkpoints, provider budgets, and tests.

This milestone runs a fixed fixture. It does not call a model, search a provider, download papers, or measure research quality. The fixture runner uses two explicit steps. LangGraph integration and provider behavior belong to the discovery work. See the [approved architecture](../../ARCHITECTURE.md) and [roadmap](../../ROADMAP.md).

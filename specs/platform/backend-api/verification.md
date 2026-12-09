# Backend API — verification and handoff

**Status:** Planned. Implementation and tests have not run.

## How the Backend API works

```text
React Frontend / CLI
  -> FastAPI (127.0.0.1, strict localhost CORS, Pydantic validation)
  -> SQLite read-only reporting assembler (session_id verified on every query)
  -> JSON responses: JobView, DashboardReport (partial or complete), StudyDetail, PassageDetail
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| BA-V01 · Backward compatibility | Existing `test_job_lifecycle.py` and discovery API clarification tests pass unchanged. | BA-01 |
| BA-V02 · Cross-session isolation | Session B querying session A's `/report`, `/studies/{id}`, or `/passages/{id}` receives `404` with zero leaked metadata. | BA-02 |
| BA-V03 · Citation trace resolution | `GET /passages/{id}` returns exact `PaperVersion`, `page`/`None`, `start`/`end`, verbatim `quote`, and context window matching `SourceDocument`. | BA-04 |
| BA-V04 · Partial report & security | Mid-run/partial `/report` exposes separate coverage counts, usage, and `InferenceDisclosure`; `/meta/config` and error handlers never expose env secrets. | BA-03, BA-05, BA-06, BA-07 |

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit/revision, commands, and pass/fail counts recorded here.
- [ ] OpenAPI schema checked against `frontend/src/api/types.ts` with Frontend owner.
- [ ] Limitations recorded before closing PR.

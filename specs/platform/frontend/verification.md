# Frontend — verification and handoff

**Status** Local dashboard implemented. See [launch guide](../../../frontend/README.md). Fresh hosted validation remains pending.

## Local acceptance on 2026-12-13

Production build and strict TypeScript checks passed. Three API tests passed against temporary SQLite jobs. Playwright tested submission, clarification, progress, reload, preview controls, bookmarking, escaping and empty candidates with simulated CLI boundaries. Chromium opened both saved runs, inspected a quoted full-text passage and visited matrix, graph, coverage and activity views. Mobile layout was checked at 390 pixels. No fresh provider calls were made. The local build uses hash routes and a separate dashboard entry point. The original acceptance cases below remain the design reference.

## How the Frontend works

```text
IntakePage (idea + constraints + pre-run InferenceDisclosure)
  -> POST /research/jobs -> URL stores ?session_id=...&job_id=...
  -> useResearchJob polls JobView (pauses/renders ClarificationBanner if needed)
  -> DashboardPage loads DashboardReport (Coverage, Studies, Matrix, EvidenceGraph, Gaps/Decisions, Usage)
  -> Clicking any passage link -> GET /passages/{id} -> PassageDrawer (PaperVersion, location, offsets, quote)
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| FE-V01 · Intake, reload & clarification | Invalid dates rejected client-side; reload preserves `(session_id, job_id)`; `awaiting_clarification` displays inline prompt and resumes polling on answer. | FE-01, FE-02 |
| FE-V02 · Partial coverage & usage | Partial run renders warning banner, per-provider outcomes, separate attempted/analyzed/abstract/failed counts, search date, `InferenceDisclosure`, and token/time usage. | FE-03, FE-07 |
| FE-V03 · Course demo trace | Clicking a gap candidate -> `reject` verdict -> conflicting passage opens `PassageDrawer` with exact `PaperVersion`, `page 1`/`Abstract`, offsets, and verbatim quote. | FE-04, FE-05, FE-06 |
| FE-V04 · Untrusted text & XSS | Seeded `<script>` tags in titles/quotes and `javascript:` URLs render inertly as text; `npm run build` succeeds with zero TypeScript errors. | FE-08 |

## Reproduce

```powershell
Set-Location frontend
npm test
npm run build
```

For the live local browser walkthrough, start FastAPI (`python -m research_gap.jobs.api --database .local/research.sqlite3`), the worker (`python -m research_gap.jobs.worker --database .local/research.sqlite3 --full`), and Vite (`npm run dev` inside `frontend/`) separately from controlled evaluation runs.

## Record before merging

- [ ] Tested commit/revision, commands (`npm test`, `npm run build`), and pass/fail results recorded here.
- [ ] Course demo end-to-end trace verified in browser against local FastAPI + worker.
- [ ] Limitations and live-demo separation noted before closing Milestone 8.

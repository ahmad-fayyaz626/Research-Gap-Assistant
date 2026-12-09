# Frontend — verification and handoff

**Status:** Planned. Implementation and tests have not run.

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

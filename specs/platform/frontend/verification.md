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

For the local browser walkthrough, build the frontend and run `python -m research_gap.dashboard` from the repository root. Keep interactive demonstrations separate from controlled evaluation runs.

## Record before merging

- [ ] Tested commit/revision, commands (`npm test`, `npm run build`), and pass/fail results recorded here.
- [ ] Course demo end-to-end trace verified in browser against local FastAPI + worker.
- [ ] Limitations and live-demo separation noted before closing Milestone 8.

## Live research map verification

On 2026-12-13 the frontend production build passed. From the repository root with `PYTHONPATH=src;tests` on Windows, run the following checks.

- `python -m unittest test_dashboard test_dashboard_map -v` passed five tests, including empty searches, rate limits, session isolation and explicit negative evidence.
- `python frontend/tests/browser.py` passed the local Chromium walkthrough including clarification, reload, shortlist, reduced motion, expansion, unsafe content, saved papers and empty results.
- Both saved reports matched the displayed totals (35 studies with 51 links and 45 studies with 56 links). Citation buttons opened highlighted passages. Checked paging and a 390 px phone viewport.
- A read-only check of a running comparison matched all 43 links and their evidence IDs across 25 studies at that instant. This is a snapshot check, not a benchmark of research quality.

A separate GET-only local preview followed one running job through 11 requests across three sources, 25 shortlisted studies with 33 source versions, and 48 links at comparison time. These are intermediate counts. Verification can add studies or change the snapshot. The expanded view passed keyboard dismissal and citation checks in Chromium.

The previous server can still display shortlisted papers and completed report graphs after a browser refresh. Load the updated dashboard process once the queue is idle to see search requests and comparison snapshots during a run. No model calls are required to render the graph.

The production build passed. Chromium verified pending labels with simulated progress and the saved plant report with one verified retention and one uncertain result. Confirmed six skipped checks and opened a highlighted citation.

## Findings audit, 2026-12-13

The production build and Chromium checks passed. The archived assessment failure is distinguished from insufficient evidence. On the fresh dashboard report, 30 search associations pointed to studies in the final comparison. Opened a related offline smartphone study, checked the abstract, highlighted a citation, checked round coverage, refinement and conflicting review notices, and verified page width at 390 pixels. A paper may match more than one search. The match count does not measure unique studies or confirmed claims.

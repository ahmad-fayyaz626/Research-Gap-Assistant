# Frontend — implementation tasks

**Status** Local dashboard implemented. See [launch guide](../../../frontend/README.md). Fresh hosted validation remains pending.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| FE-T01 · Vite + React + TS scaffold & API client | Backend API (`BA-T01`) | Initialize `frontend/` (`package.json`, `tsconfig.json`, `vite.config.ts`), `api/types.ts`, `api/client.ts`, and `safeExternalUrl()` (`http:`/`https:` allowlist). | `client.test.ts` |
| FE-T02 · `useResearchJob` hook & Intake page | FE-T01, BA-T01 | Implement `IntakePage` (client validation, pre-run `InferenceDisclosure` banner), URL-persisted `(session_id, job_id)`, polling loop, and inline `ClarificationBanner`. | `IntakePage.test.tsx`, `useResearchJob.test.ts` |
| FE-T03 · Coverage summary & Studies table | FE-T02, BA-T03 | Build `CoverageSummary` (partial warnings, provider coverage, separate attempted/analyzed/abstract-only/failed counts) and `StudiesTable` (preprint+published badges, safe external links). | `CoverageSummary.test.tsx` |
| FE-T04 · Comparison matrix & interactive graph | FE-T03 | Build `ComparisonMatrix` (verbatim originals + normalized tags + distinct unknown badges) and `EvidenceGraph` where clicking edges opens backing citations. | `ComparisonMatrix.test.tsx`, `EvidenceGraph.test.tsx` |
| FE-T05 · Gap cards, revision chains & critic decisions | FE-T03, BA-T03 | Build `GapDecisionList` showing up to `5` candidates, `author_reported` vs `analyst_inference` tags, qualitative strength, revision timeline, and split supporting/conflicting passage lists. | `GapDecisionList.test.tsx` |
| FE-T06 · `PassageDrawer`, usage footer & XSS audit | FE-T04, FE-T05, BA-T04 | Implement `PassageDrawer` (`GET /passages/{id}` highlighting verbatim quote, version, page/Abstract, offsets), `UsageDisclosure`, and XSS/unsafe-URL tests. | `PassageDrawer.test.tsx`, `security.test.tsx` |
| FE-T07 · End-to-end local browser walkthrough | FE-T06, Milestone 7 | Run React UI against live FastAPI + worker; follow one candidate from cited passage → counter-search → critic decision → `PassageDrawer` and record results in `verification.md`. | Manual + `verification.md` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| FE-01, FE-02, FE-07 · Intake, disclosure, polling, clarification & usage | FE-T01, FE-T02, FE-T06 |
| FE-03, FE-08 · Partial coverage honesty & XSS-safe rendering | FE-T01, FE-T03, FE-T06 |
| FE-04, FE-05, FE-06 · Matrix, graph, gaps/decisions & end-to-end citation trace | FE-T04, FE-T05, FE-T06, FE-T07 |

Close Milestone 8 after `npm test`, `npm run build`, XSS checks, and the local end-to-end walkthrough pass and are recorded in [verification.md](verification.md).
Test new submission, progress, reload, clarification, archived evidence, safe rendering and mobile layouts.

- Verify search and shortlist transitions, snapshot isolation, exact link counts, selection, mobile fit, citation access and reduced motion.

Check unavailable studies, multi-study checks, no extra calls, provisional retention, pending status, replay and the completed report.

Check the saved plant run, cold-start pacing, replay, oversized inputs, invalid plan, counterexample, unavailable providers, query caps and UI. Keep controlled fixtures separate from live jobs.

Check unrelated sessions, earlier revisions, missing ledgers and abstract-only matches. Verify the saved plant report's actual search associations in Chromium.

Check the inconsistent third decision, the refined first question and mobile width in the saved report.

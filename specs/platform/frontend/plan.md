# Frontend — implementation plan

**Status** Local dashboard implemented. See [launch guide](../../../frontend/README.md). Fresh hosted validation remains pending.

## Delivery boundary

Build the researcher UI inside the existing `frontend/src/` directory structure (`api/`, `components/`, `hooks/`, `pages/`, `styles/`) against the localhost [Backend API](../backend-api/spec.md). Keep all engine logic, ranking, and verification strictly on the backend so the frontend stays a transparent presentation layer. Unit and component tests run offline with mocked `fetch` responses before running a full live local walkthrough against FastAPI and the worker.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| React & TypeScript | Strict typed component architecture with automatic text escaping. |
| Vite | Fast local dev server (`127.0.0.1:5173`) and production bundle builder. |
| Graph rendering library (lightweight SVG/Canvas or `cytoscape` / `@xyflow/react`) | Render interactive NetworkX node/edge graphs with node-type color coding and edge click selection for passage inspection. |
| Vitest & React Testing Library | Run offline component, polling-hook, citation-drawer, and XSS safety checks. |

```text
frontend/
  package.json                         React, TypeScript, Vite, graph library, Vitest + Testing Library
  tsconfig.json
  vite.config.ts                       localhost dev server & optional /research proxy
  index.html
  src/
    main.tsx
    App.tsx                            Intake <-> Dashboard routing via URL query/hash (session_id, job_id)
    api/
      types.ts                         TypeScript interfaces mirroring contracts.py and Backend API DTOs
      client.ts                        fetch wrappers (config, submit, poll, clarify, report, passage, study) + safeUrl()
    hooks/
      useResearchJob.ts                polling loop, clarification pause/resume, reload recovery
      usePassageDrawer.ts              on-demand GET /passages/{id} fetch + drawer state
    pages/
      IntakePage.tsx                   idea form, constraints, pre-run InferenceDisclosure banner
      DashboardPage.tsx                polling header, partial-run alert, tabbed matrix/graph/gaps/studies views
    components/
      ClarificationBanner.tsx          inline question + answer submission when awaiting_clarification
      CoverageSummary.tsx              provider status table + attempted/analyzed/abstract/failed metrics
      StudiesTable.tsx                 ranked studies, version badges (preprint+published), availability/parse status
      ComparisonMatrix.tsx             study x field matrix preserving original text, normalized tags, explicit unknowns
      EvidenceGraph.tsx                interactive typed graph; clicking edge inspects backing evidence
      GapDecisionList.tsx              up to 5 gaps, author vs inference tags, revision chain, support vs conflict sides
      PassageDrawer.tsx                exact PaperVersion, document location (page/Abstract), offsets, verbatim highlight
      UsageDisclosure.tsx              search date, corpus_id, model data-flow disclosure, tokens/calls/time/cost
    styles/
      tokens.css
      dashboard.css
```

## Data contracts

Mirror [Backend API](../backend-api/plan.md) schemas strictly in `frontend/src/api/types.ts`:

| Type | Key fields and UI constraints |
| --- | --- |
| `RuntimeConfigView` | Drives the pre-submit data-flow disclosure banner (`is_local_model`, `model_identity`, `providers`, study limits). |
| `JobView` | Drives progress bar, stage label, live study/provider counts, and `awaiting_clarification` inline UI. |
| `DashboardReport` | Single payload powering `CoverageSummary`, `StudiesTable`, `ComparisonMatrix`, `EvidenceGraph`, `GapDecisionList`, and `UsageDisclosure`. |
| `PassageDetail` | Powers `PassageDrawer` highlighting `quote` inside `[context_before, quote, context_after]` alongside `PaperVersion` metadata. |

## Execution and persistence

1. **Initialize intake with pre-run disclosure.** On mount of `IntakePage`, call `fetchConfig()` to display model locality (`Local Ollama` vs `Hosted API`), external search providers, and local embeddings status before the researcher submits.
2. **Manage active run lifecycle in URL state.** When `submitResearch()` returns `202` with `{session_id, job_id}`, persist them in URL search params (`?session_id=...&job_id=...`) so refreshing recovers seamlessly. `useResearchJob` polls `pollJob()` every `1.5s`, pauses interval timers if `status === "awaiting_clarification"`, and triggers `fetchReport()` on stage progress or completion.
3. **Render honest partial & unknown states.** Distinct visual styling separates `supported`, `explicit_negative`, `unreported`, `insufficient_evidence`, and `unavailable` matrix cells, and surfaces per-provider errors (`partial`/`failed`) prominently at the top of `DashboardPage`.
4. **Trace citations end-to-end.** Every passage badge across `ComparisonMatrix`, `EvidenceGraph`, and `GapDecisionList` triggers `openPassage(passageId)` calling `fetchPassage(sessionId, passageId)` and sliding open `PassageDrawer` showing exact `PaperVersion`, `page`/`Abstract`, character offsets, and verbatim text.
5. **Sanitize external links & text.** `safeExternalUrl(raw)` parses via `new URL()` and permits only `http:` and `https:`; all external strings render via standard JSX `{text}` nodes only.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Invalid client input (`idea` blank or reversed dates) | Highlight field error inline; issue zero API calls. |
| Backend unreachable or transient `5xx` during polling | Show non-blocking connection alert with manual retry button while keeping visible state intact. |
| `404` session/job/passage not found | Stop polling immediately and display clear not-found message with link back to Intake. |
| `failed` job or zero retrieved studies | Render failure summary, provider coverage outcomes, and usage consumed cleanly without crashing downstream panels. |

## Testing and verification

Test all hooks and components offline with mocked API payloads (`edge-latency-v1`-equivalent `DashboardReport`, partial provider/PDF failures, clarification round-trip, XSS strings, and `javascript:` URLs), plus verify a live end-to-end browser run against FastAPI and the local worker.

```powershell
Set-Location frontend
npm test
npm run build
```

## Local delivery

A separate localhost dashboard entry point serves the compiled frontend and runs existing CLI processes serially against isolated job directories. Persist stage progress and expose scoped read-only projections. Explicitly distinguish saved demonstrations from new live runs. Support restart after errors without repeating successful work. Test without initiating hosted model calls.

Read a session-scoped projection in the existing progress poll. Render a keyboard-accessible SVG with selectable nodes and a detail panel. Use the pinned final snapshot in completed reports. Avoid worker locks and new model calls during live updates. Respect reduced motion.

For new dashboard jobs supply readable version availability to the reasoner, prioritize distinct cited studies for the leading candidate, cap enrichment to the reserved budget and display recorded checks and final decisions separately.

Restore dispatch history before concurrent screening. Compact repeated quote context before giving up on a large decision. In interactive verification, bound plan retries and persist revision-specific fallback counter queries with the plan. Display assessment failures and actual search coverage.

Read the existing verification selection ledger within the current session and job. Join revision IDs to their parent gap, intersect with final report studies, retain round and search side, and display the original abstract with its source.

Use the stored adjudication reason code and revision identity in the findings view. Keep the original decisions and citations intact.

# Dependency-ordered roadmap

Before implementing each milestone, prepare the feature specification, implementation plan, and task list for its modules. Use the acceptance checks below to keep each increment demonstrable. [ARCHITECTURE.md](ARCHITECTURE.md) owns the cross-module contracts and budget defaults.

**Status (2026-12-12).** Implementation and validation are tracked separately. *Implemented* means built and passing the offline suite (`Ran 676 tests — OK (skipped=4)`). *Validated* means the milestone's acceptance check was shown with live or real data. [HANDOVER.md](HANDOVER.md) has the details and the next steps.

| Milestone | Implementation | Validation and acceptance | Still pending |
| --- | --- | --- | --- |
| 1. Contracts and fixtures | Complete | Validated offline | None |
| 2. Local job lifecycle | Complete | Validated (API, worker, restart) | None |
| 3. Planning and discovery | Complete | Validated offline and live | None |
| 4. Acquisition and evidence retrieval | Complete | Validated offline and live | None |
| 5. Paper analysis (Engine 2) | Complete | Offline; live on the fast path | **Engine 2 production acceptance on fresh papers** |
| 6. Comparison and candidates (Engines 3–4) | Complete on the decision-first path | Live: 10 DF-T9 runs, 191–308 s, at most 17 Luna calls | **Engine 3 real-data audit (RC-T07 layer 4)**; DF-T11 proposed |
| 7. Critic and corpus reconciliation (Engine 5) | Complete (EV-T00 to EV-T13, branch `feature/engine-5`) | Offline acceptance passes. Live: EV-T11 (7 runs) and EV-T12 (12 runs). EV-T13 replayed 19 saved runs with zero calls | **EV-T13 live validation, Parts A and B (owner approval needed)**, then the merge review into `team/integration` |
| Unified worker and API read layer (between 7 and 8) | Not started; specs ready | — | Everything |
| 8. Research dashboard | Not started | — | Needs the owner's go-ahead |
| 9. Controlled experiment and delivery | Not started | — | Everything |

| Milestone | Depends on | Deliverable and acceptance check |
| --- | --- | --- |
| 1. Research contracts and evaluation fixtures | Approved architecture | Define session, study/version, passage, extraction, candidate, and decision contracts. Freeze a small starting corpus and a wider discoverable pool with known counterexamples. Include an abstract-only study, an unknown field, and a preprint/publication pair. Team members begin passage labels and agree on a review rubric before evaluating outputs. |
| 2. Local job lifecycle | 1 | Submit an idea to FastAPI, receive IDs immediately, and poll progress while the separate worker runs a fixture stage. Interrupt and resume the worker. Verify one active analysis and no duplicated committed artifacts or study counts. |
| 3. Planning and discovery | 1–2 | Implement the model interface and first configured backend, then the planner and common discovery contract. Run discovery across OpenAlex, CORE, and arXiv. Test runs with one or two sources unavailable and distinguish a total outage from a successful empty search. Verify constraint preservation, relevance ranking, cross-provider deduplication, and visible partial coverage during a provider failure. Replay a sparse-result fixture that triggers a revised query. |
| 4. Acquisition and evidence retrieval | 2–3 | Acquire permitted sources, record access and parsing status, preserve page/abstract references, and build the local passage index. Resolve sampled citations to the original text. Replay a failed download and a partial index write without consuming extra study slots. |
| 5. Paper analysis | Completed discovery for screening; 4 for full-text evidence | Screen abstracts for six preliminary fields and a principal result. Index available exact-version text and verify material claims through bounded on-demand retrieval. Use comprehensive field-centric reading for escalation. Hand version-bound status and cited evidence to comparison. Measure incomplete coverage, citation support, and usage. [Developer handoff](specs/002-research-understanding/developer-guide.md) |
| 6. Comparison and candidate generation | 5 | Build the matrix and graph, then generate scoped candidates with passage-backed rationales. Check that two versions of a study contribute one observation and that an unknown field cannot become evidence of absence. On the [decision-first path](specs/platform/decision-first/spec.md), return one verdict and up to five literature gaps within about six minutes and eighteen Luna calls. Abstract evidence is labelled, and verified only where it decides the answer. |
| 7. Critic and corpus reconciliation | 3–6 | Run supporting and conflicting searches through the shared pipeline. Use seeded evidence to exercise retain, refine, reject, and uncertain outcomes. Show that evidence found for one candidate can change another. Verify final corpus versions, global limits, early stopping, and replay-safe decisions. |
| 8. Research dashboard | 2, 7 | Complete a local run from the React/TypeScript interface. Poll progress, inspect partial results and coverage, and follow a decision through its revision history to supporting and challenging passages. Expose model data flow and usage. Demonstrate live discovery separately from frozen evaluation. |
| 9. Controlled experiment and delivery | 1, 7–8 | Run all four systems. Compare fixed and adaptive workflows under matched starting conditions, tools, model, and budgets. Collect team ratings independently where feasible. Report quality, decision errors, latency, tokens, and estimated cost. Use representative pilot workloads to set operating defaults before the final evaluation. Deliver the dashboard and experimental findings, including limitations. |

# Engine 5 — implementation tasks

**Status:** Not started.

**Before EV-T01.**

- **EV-T00 · Measure.** The [decision-first amendment](spec.md#decision-first-amendment-approved-2026-12-12) (EV-A to EV-F) was approved on 2026-12-12. One live probe on a finished fast-path job then measures the calls and time of one critic round, and the values in EV-C are fixed from it.
- **Storage.** EV-T01's SQLite tables are optional: start with the shared strategy ledger, as Engine 4 did (see the [plan](plan.md#building-on-the-fast-path)).
- **Entry points.** EV-T04 needs the new acquisition entry point for critic studies, and a screening call that accepts an explicit study list.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| EV-T01 · Contracts & SQLite verification ledger | Engines 1–4 | Define `verification/contracts.py` (`VerificationLimits`, `CriticQueryPlan`, `RoundOutcome`, `VerificationResult`) and additive `verification_rounds`, `critic_attempts`, `revisions`, `decisions` SQLite tables. Verify fresh and existing DB migrations. | `test_contracts.py`, `test_workflow.py` |
| EV-T02 · Balanced critic planner & verdict validator | EV-T01 | Implement `CriticModel` structured interface generating supporting + counterexample queries while preserving date/language filters, and validate `Decision` disjointness, non-empty evidence rules, and `corpus_id` membership. | `test_critic.py` |
| EV-T03 · Claim refinement chain & recheck guard | EV-T01, EV-T02 | Implement `refine` -> new `CandidateRevision(previous_revision_id=...)` transitions and prove an old revision's verdict never auto-validates the narrowed wording. | `test_reconciler.py` |
| EV-T04 · Shared ingestion & study-slot deduplication | EV-T01, DP-T06, RG-T07, RU-T06 | Filter critic search hits against existing `study_attempts`, route only genuinely new unique studies (`<= 10`/round, `<= 45` total) through Milestone 4 and Engine 2, and preserve query provenance. | `test_workflow.py` |
| EV-T05 · Corpus advancement & cross-candidate reassessment | EV-T03, EV-T04, RC-T06 | Mint incremented `CorpusSnapshot`, trigger Engine 3 matrix/graph rebuild, and reassess all active candidates so new evidence found for one gap can resolve another. | `test_reconciler.py` |
| EV-T06 · Early stop, outage honesty & bounded LangGraph loop | EV-T02–T05 | Wire the 2-round LangGraph critic workflow; stop early on decisive `reject`/`retain`, keep outage-blocked candidates `uncertain`, and enforce global call/token/time/study caps. | `test_workflow.py` |
| EV-T07 · Crash-restart replay & `edge-latency-v1` trace | EV-T06 | Interrupt worker mid-Round 1 and mid-reassessment; resume without duplicating study slots, revisions, or charges; verify `edge-latency-v1` flips `gap-v1` to `reject` on `expanded-v2`. | `test_workflow.py` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| EV-01, EV-07 · 2-round / 10-per-round / 45-total caps & early stopping | EV-T04, EV-T06 |
| EV-02, EV-03, EV-08 · Dual-sided search, shared pipeline & outage honesty | EV-T02, EV-T04, EV-T06 |
| EV-04, EV-05, EV-06 · Corpus reconciliation, 4 verdicts & refinement rechecks | EV-T02, EV-T03, EV-T05, EV-T07 |
| EV-09 · Write-ahead reservations & replay safety | EV-T01, EV-T07 |

Close Milestone 7 after offline workflow tests, `edge-latency-v1` end-to-end verification, and crash-replay gates pass and are recorded in [verification.md](verification.md).

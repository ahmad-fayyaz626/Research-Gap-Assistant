# Workflow Orchestration — implementation tasks

**Status:** Proposed. Implementation has not started.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| WO-T01 · Orchestration contracts & additive SQLite schema | Milestones 1–3 | Define `workflow/contracts.py` (`GlobalLimits`, `InferenceDisclosure`, `StageRecord`, `RunUsageSummary`) and additive `workflow_runs`, `workflow_stages`, `budget_ledger` tables. Test fresh and Milestone 3 DB upgrades. | `test_contracts.py`, `test_migration.py` |
| WO-T02 · Shared write-ahead budget ledger | WO-T01 | Generalize `Journal` into `BudgetLedger` tracking cross-engine `study_attempts`, calls, tokens, cost, and clarification pause-adjusted wall clock. Prove denied reservations never dispatch external work. | `test_budget_ledger.py` |
| WO-T03 · Deterministic controller & top-level LangGraph | WO-T01, WO-T02, Engines 1–5 | Build `workflow/graph.py` connecting Discovery → Acquisition/RAG → Understanding → Comparison → Gaps → Verification → Reporting with stage-level checkpoint skipping on replay. | `test_full_workflow.py` |
| WO-T04 · Partial-run propagation & zero-study short-circuit | WO-T03 | Verify empty discovery skips downstream engines cleanly to Reporting, and partial provider/PDF failures propagate as `partial` without aborting valid evidence. | `test_full_workflow.py` |
| WO-T05 · `ResearchPipelineWorker` & backward compatibility | WO-T03, WO-T04 | Wire `--full` mode into `src/research_gap/jobs/worker.py`, preserve `--fixture` and `--discover`, and verify crash-restart mid-pipeline via subprocess worker tests. | `test_full_workflow.py` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| WO-01, WO-07 · Mode compatibility & additive SQLite migrations | WO-T01, WO-T05 |
| WO-02, WO-06 · Stage checkpoint resume & partial-run propagation | WO-T03, WO-T04, WO-T05 |
| WO-03, WO-04 · Controller guards & shared global budget ledger | WO-T02, WO-T03 |
| WO-05 · Explicit model data-flow disclosure | WO-T01, WO-T05 |

Close Workflow Orchestration integration after all offline workflow tests and existing Milestone 1–3 regression tests pass and are recorded in [verification.md](verification.md).

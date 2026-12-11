# Workflow Orchestration — implementation plan

**Status:** Not started. Read the [decision-first amendment](spec.md#decision-first-amendment-approved-2026-12-12) first. Under it, the `understanding`, `comparison` and `gap_discovery` nodes below become a single call to `run_fast_path`, which reports the stages `screen` to `gaps`. `BudgetLedger` then aggregates the existing discovery journal and Engine 2 strategy ledger instead of re-reserving their calls.

## Delivery boundary

Workflow orchestration unites Milestone 2's job queue (`src/research_gap/jobs/`), Milestone 3's discovery workflow, and Milestones 4–7's downstream engines behind one LangGraph coordinator inside the worker process. Keep existing `FixtureWorker` and `DiscoveryWorker` paths working throughout integration so no team member's existing tests break while engines land incrementally.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | `sqlite3` atomic transactions, `time` / injectable test clock, `contextlib`, and error redaction. |
| Pydantic | Validate `GlobalLimits`, `InferenceDisclosure`, `StageRecord`, and budget entries at boundaries. |
| LangGraph | Coordinate top-level `StateGraph` across engines with conditional clarification pauses and budget-aware early exits. |
| `unittest` | Test unified graph routing, controller guards, cross-engine budget enforcement, DB migration, and crash replay. |

```text
src/research_gap/
  workflow/
    __init__.py
    contracts.py                       RunMode, GlobalLimits, InferenceDisclosure, StageRecord, RunUsageSummary
    budget.py                          SQLite global budget_ledger (reserve/settle across engines, pause clock)
    repository.py                      workflow_runs, workflow_stages, stage checkpoint commits & DB migration
    graph.py                           top-level LangGraph StateGraph wiring Discovery -> Acquisition/RAG -> Understanding -> Comparison -> Gaps -> Verification -> Reporting
  jobs/
    worker.py                          add ResearchPipelineWorker (--full mode) alongside FixtureWorker & DiscoveryWorker
tests/workflow/
  test_contracts.py                    GlobalLimits & InferenceDisclosure validation
  test_budget_ledger.py                cross-engine reserve/settle, clarification pause clock, 45-study/token caps
  test_migration.py                    fresh DB + Milestone 3 DB upgrade preserving existing fixture/discovery jobs
  test_full_workflow.py                end-to-end frozen pipeline, partial coverage propagation, mid-pipeline crash replay
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `RunMode` | `Literal["fixture", "discovery", "full"]`. |
| `GlobalLimits` | `initial_target` (`20..30`, default `25`), `max_total_studies` (`45`), `max_gaps` (`5`), `critic_rounds` (`2`), `critic_studies_per_round` (`10`), `max_provider_calls`, `max_model_calls`, `max_model_tokens`, `max_seconds`, and optional `max_estimated_cost`. |
| `InferenceDisclosure` | `model_identity`, `is_local_model`, `model_endpoint_host`, `is_local_embeddings` (`True`), `transmits_idea_to_model`, `transmits_passages_to_model`, `external_search_providers`, and `note`. |
| `StageRecord` | `job_id`, `stage_name`, `status` (`pending`, `running`, `completed`, `partial`, `failed`), `started_at`, `finished_at`, `artifact_ref`, and `summary`. |
| `RunUsageSummary` | `attempted_studies`, `analyzed_studies`, `provider_calls`, `model_calls`, `model_tokens`, `unresolved_calls`, `elapsed_seconds`, and `estimated_cost`. |

## Execution and persistence

1. **Initialize and disclose.** When `ResearchPipelineWorker` claims a job, initialize `workflow_runs` and `workflow_stages` inside SQLite, record `InferenceDisclosure` from worker settings (never logging credentials), and start elapsed wall-clock tracking.
2. **Coordinate via top-level LangGraph.** Route nodes `discovery` → `acquisition_and_indexing` → `understanding` → `comparison` → `gap_discovery` → `verification` → `reporting`. Before entering each node, check `workflow_stages`: if already committed (`completed` or `partial`), hydrate its SQLite summary and jump to the next uncommitted node.
3. **Centralize budget reservations.** Provide `BudgetLedger` (generalizing `discovery/repository.py`'s write-ahead `Journal` pattern) so Engine 1, optional Engine 3 normalizer, Engine 2, Engine 4, and Engine 5 reserve against one shared `budget_ledger (job_id, engine, operation, number, kind, reserved_tokens, actual_tokens, estimated_cost, started, payload)`.
4. **Handle clarification pause without time leak.** When `discovery` returns `status="clarification"`, persist `paused_at`, set stage `clarification`, and exit `run_next()` cleanly. When `answer_question` runs, shift effective start time by `answer_time - paused_at` so wait time never erodes `max_seconds`.
5. **Finalize atomically.** On `reporting`, compute overall status (`completed` vs `partial` vs `failed`), summarize `RunUsageSummary` and `InferenceDisclosure`, and mark `jobs.status` terminal inside one SQLite write transaction.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Discovery returns `0` eligible studies | Skip Acquisition/Understanding/Comparison/Gaps/Verification and publish `reporting` explaining empty/failed discovery coverage. |
| Global budget hits ceiling mid-run | Controller denies new reservations (`BudgetExhausted`); current engine finishes safely, unresolved gaps default to `uncertain`, and workflow advances to `reporting`. |
| Unexpected exception inside an engine | Catch at worker orchestration boundary, persist safe sanitized error on `jobs` without overwriting committed earlier stages, and release `worker_slot`. |
| Competing worker launched during active run | `worker_slot` raises `WorkerBusy` immediately without modifying database state. |

Keep raw private research ideas, user inputs, and retrieved passages out of logs; redact URLs/headers on exception capture.

## Testing and verification

Verify backward compatibility with Milestone 2/3 tests, schema migration from a populated Milestone 3 DB, clock exclusion during clarification pause, budget exhaustion cutoff, and subprocess crash/restart recovery between engines using frozen adapters.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/workflow -v
```

# P1 — Workflow Orchestration

**Status:** Not started. The decision-first amendment below was approved by the owner on 2026-12-12.

## Decision-first amendment (approved 2026-12-12)

Engines 2–4 already run as one replay-safe chain: `research_gap.gaps.runner.run_fast_path` (see [decision-first](../decision-first/spec.md)). A worker that wraps that chain delivers the `full` mode, so there is no need to rebuild the stages from scratch.

- **Stages.** In `full` mode the stages are `discovery`, `screen`, `acquire`, `index`, `compare`, `decide`, `gaps`, an opt-in `verification` (Engine 5, EV-A) and `reporting`. The fast path's `progress(stage, detail)` callback is the natural place to commit each `StageRecord`.
- **Resume (WO-02).** Every fast-path stage already replays committed work with zero model calls. Resuming after a crash can therefore call `run_fast_path` again. A per-stage skip is an optimisation, not a correctness need.
- **One ledger (WO-04).** Luna calls are already reserved before dispatch in the Engine 2 strategy ledger, and discovery calls in the discovery journal. The run-wide `budget_ledger` should aggregate those records for limits and reporting. It should not reserve the same call a second time, which would double-charge it. The fast path's limits are 18 Luna calls after discovery, with 8 reserved for gaps.
- **Opt-in comprehensive reading.** Comprehensive reading (`verify`) is not a `full`-mode stage (DF-A).

## Start here

Workflow orchestration connects Engines 1–5 and Milestone 4 inside the local worker process using LangGraph. It enforces one active analysis at a time, owns the run-wide budget ledger and deterministic controller checks, commits stage checkpoints in SQLite for crash recovery, and records explicit model data-flow disclosures. It does not replace the engines' domain rules or execute inside the FastAPI HTTP process.

1. [Milestone 2](../../000-local-job-lifecycle/spec.md) establishes single-worker claiming and [Milestone 3](../../001-research-discovery/spec.md) runs Engine 1 in `--discover` mode.
2. Platform workflow orchestration integrates Milestone 4 through Engine 5 under one unified run lifecycle while keeping `--fixture` and `--discover` modes intact. Start with the [task list](tasks.md) and follow the [plan](plan.md) for the LangGraph state machine, global budget ledger, and additive SQLite schema.
3. [Backend API](../backend-api/spec.md) reads the stage outputs and progress persisted by this orchestrator.

**Outcome.** Execute an end-to-end research run cleanly from idea submission through discovery, acquisition, indexing, extraction, comparison, gap synthesis, and critic verification—resuming safely after crashes, enforcing global budgets, and disclosing external model data flows.

## Scope and boundaries

This package spans Milestones 4–7 in the [roadmap](../../../ROADMAP.md). Follow [ARCHITECTURE.md](../../../ARCHITECTURE.md) for single-active-analysis execution, controller tool validation, replay-safe SQLite checkpointing, global budgets, and privacy disclosure.

| Boundary | Responsibility |
| --- | --- |
| Worker → orchestrator | Acquire `worker_slot`, claim one `running` or `queued` job, construct configured adapters (`providers`, `llm`, `embedder`, `acquisition`, `rag`), and invoke the run mode. |
| Deterministic controller | Inspect every model-proposed query, retrieval expansion, or claim action against session scope, allowed transitions, and remaining run budgets before execution. |
| Global budget ledger | Track and enforce shared ceilings across all engines (`25` initial studies, `5` candidate gaps, `2` critic rounds of `10` new studies, `45` total attempted studies, plus calls, tokens, wall-clock seconds, and optional estimated cost). |
| LangGraph orchestrator | Route stages (`discovery` → `acquisition_and_indexing` → `understanding` → `comparison` → `gap_discovery` → `verification` → `reporting`) and pause/resume cleanly on clarification. |
| Orchestrator → SQLite | Persist stage checkpoints, progress views, partial-run flags, and `InferenceDisclosure` atomically for API polling and crash recovery. |

## Inputs and outputs

**Inputs.** `ResearchSession`, `JobIds`, `RunMode` (`fixture` | `discovery` | `full`), `GlobalLimits` (with defaults calibrated during Milestone 9 pilots), configured backend/model adapters, and any clarification response submitted via the API.

**Outputs.** Persist and return:

- Durable stage progress on `workflow_runs` and `workflow_stages` (`pending`, `running`, `completed`, `partial`, `failed`, `awaiting_clarification`) mapped cleanly into `JobView` for polling.
- One consolidated `RunBudgetUsage` breakdown (`attempted_studies`, `provider_calls`, `model_calls`, `model_tokens`, `unresolved_calls`, `elapsed_seconds` excluding clarification wait time, and `estimated_cost`).
- Explicit `InferenceDisclosure` recording whether the configured LLM is local or hosted, what session/paper text is transmitted to it, which external literature providers are contacted, and confirming local embeddings.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| WO-01 | Preserve backward-compatible `--fixture` and `--discover` worker modes alongside `--full` end-to-end orchestration. Enforce one active analysis at a time via `worker_slot` and SQLite's `one_running_job` constraint regardless of mode. |
| WO-02 | Record committed stage checkpoints in SQLite (`discovery`, `acquisition_and_indexing`, `understanding`, `comparison`, `gap_discovery`, `verification`, `reporting`). On worker restart, resume directly from the first uncommitted stage without re-executing completed engines or duplicating outputs. |
| WO-03 | Enforce deterministic controller checks around every model-driven step. Models may only propose structured data (`Query`, `Extraction`, `CandidateRevision`, `CriticVerdict`); application code validates inputs, picks permitted tool destinations, enforces `session_id` boundaries, and rejects unauthorized targets. |
| WO-04 | Track shared run budgets in one SQLite `budget_ledger` with pre-dispatch reservation and post-call settlement (`reserve` / `settle`). Pause wall-clock elapsed accounting while a job is in `awaiting_clarification` so waiting for user input does not consume execution seconds. |
| WO-05 | Build and persist `InferenceDisclosure` at job start, recording exact model identity, whether inference leaves the local host (`is_local_model`), local embedding configuration, and the external providers receiving query terms. Keep secrets and raw private research inputs out of routine logs. |
| WO-06 | Propagate non-fatal partial coverage gracefully downstream: if discovery finishes `partial`, or some PDFs fail acquisition/parsing, or critic searches partially time out, advance remaining stages cleanly and mark the final run `partial` with transparent warnings rather than discarding committed evidence. |
| WO-07 | Apply all workflow schema additions idempotently (`CREATE TABLE IF NOT EXISTS` / guarded additive migrations) so existing Milestone 2/3 SQLite databases upgrade cleanly with zero data loss. |

## Acceptance criteria

Exercise these cases offline with frozen providers, stubbed engines/models, a fake clock, and temporary SQLite databases (including pre-existing Milestone 3 database snapshots).

| Case | Observable result |
| --- | --- |
| Full pipeline & disclosure (`WO-01`, `WO-05`) | Submitting a job in `full` mode records `InferenceDisclosure`, executes all stages in order through LangGraph, and updates `JobView` stage/progress fields until `completed`. |
| Inter-stage crash recovery (`WO-02`, `WO-04`) | Killing the worker subprocess immediately after Engine 2 commits and restarting it skips Discovery, Acquisition, and Engine 2, resumes at Engine 3, and preserves exact study and token counts. |
| Clarification clock pause (`WO-04`) | Pausing at `awaiting_clarification` for `600s` on a fake clock and answering through the API adds `0s` of wait time against the run's execution deadline. |
| Global budget cutoff (`WO-03`, `WO-04`, `WO-06`) | Exhausting global token or study caps inside Engine 2 or Engine 5 halts further external/model dispatch cleanly, completes Reporting with `partial`/`uncertain` annotations, and never throws an unhandled crash. |
| Compatibility & DB upgrade (`WO-01`, `WO-07`) | Existing `tests/test_job_lifecycle.py` and `tests/discovery/` tests pass without modification on both fresh databases and migrated Milestone 3 databases. |

## Proposed defaults

1. **Study ceilings.** `25` initial studies (configurable `20..30`), up to `5` candidate gaps, `2` critic rounds of up to `10` new studies each, `45` total attempted unique studies.
2. **Time & monetary ceilings.** Keep configurable defaults in `GlobalLimits`, calibrated on Milestone 9 pilot runs before locking final evaluation values.
3. **Mode safety.** Default CLI/API mode keeps backward compatibility with existing tests unless `--full` or `mode="full"` is explicitly requested.

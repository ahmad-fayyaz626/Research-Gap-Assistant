# EV-T03 · Input loader and verification ledger

**Depends on:** EV-T01 · **Requirements:** EV-B, EV-09, EV-M, EV-N, F6 · **Status:** Done (2026-12-12)

## Goal

Give Engine 5 one module, `verification/store.py`, that:

1. reads the finished fast-path result **without a model, credentials or network**;
2. reads and writes Engine 5's own ledger entries idempotently;
3. counts Engine 5's Luna calls across its three strategies;
4. keeps a persisted elapsed-time total, so a resumed run respects the time budget.

## Inputs and outputs

- **Input:** an `AcquisitionRepository` scoped to (session, job).
- `load_fast_path(repo) -> FastPathInput` holds `decision: DecisionResult`, `gaps: GapDiscoveryResult`, `gaps_key`, `idea`, the stored `DiscoveryRequest` filters (from `discovery_runs.request`) and `settings_fingerprint`.
  - It raises `ValueError("run the fast path first")` when there is no stored `@gaps` result.
  - If several `@gaps` results exist, it chooses the one whose `snapshot_id == decision.final_snapshot_id`. If none matches, it raises a clear error.
- `VerificationLedger(repo, model_identity, settings)` offers:
  - `get(document, operation)` and `put(document, operation, payload)`. `put` is insert-or-ignore and returns the stored value, as `StrategyStore.plan` does.
  - `put_many([(document, operation, payload), ...])`, which writes all entries in **one** transaction.
  - `calls_used() -> int`, which counts every row (settled, failed, pending or unresolved) in `engine2_strategy_calls` for this job with strategy in `{verification, verification_screening, verification_on_demand}`.
  - `usage()`, which reports input and output tokens, unresolved calls and estimated cost over the same strategies.
  - `record_stage(stage, round, seconds)` and `elapsed() -> float`. `elapsed` is the sum of the recorded stage seconds plus the time since this invocation started.

## Files

- New: `src/research_gap/verification/store.py`
- New: `tests/verification/test_store.py`
- Read only: `understanding/strategy_store.py` (schema, `plan`), `gaps/literature.py` (`STRATEGY`, `GAPS_REVISION`, result key), `gaps/decide.py` (`RESULT_KEY`), `discovery/repository.py` (`discovery_runs`)

## Design notes

- Read the stored results with plain `SELECT`s on `engine2_strategy_plans`, filtered by `session_id`, `job_id`, `strategy` and `document_id`, with the operation prefix `result:` or `result-v2:`. Do **not** construct `StrategyStore(..., "gap_discovery", ...)`. Its constructor would need the fast path's exact configuration, and it writes a run row.
- `put_many` may add a small `StrategyStore.plan_many` (one `jobs.write()` transaction), or run the same `INSERT OR IGNORE` statements itself inside one `jobs.write()`. Prefer the second, which needs no change to the shared store.
- The ledger configuration for strategy `verification` is `stable_key("verification-v1", model.identity, settings.model_dump_json())`. The `verification_screening` and `verification_on_demand` strategies have their own fixed configurations, owned by EV-T06 and EV-T04. A mismatch raises `"resume with the same strategy configuration"`, as today.
- Every read and write is scoped by `repo.scope` (AGENTS.md).
- Wrap every write in `worker_slot(repo.jobs.path)`, as the fast path does.

## Out of scope

The call logic (EV-T07), the search journal (EV-T05).

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [x] `evaluation.md` and `tasks.md` are updated.

**As built.**
- `VerificationLedger(repo, model_identity, settings, *, clock=time)`. The configuration is `stable_key("verification-v1", model_identity, settings.model_dump_json())`, so it is the same one `structured_call` derives. `VerificationLimits` is therefore not part of it.
- Stage times are stored as `@verification / elapsed:<round>:<stage>` (insert-or-ignore, so a replayed stage keeps its first value). `elapsed()` does not count a stage recorded in the same invocation twice.
- `FastPathInput.request` is the stored `DiscoveryRequest`, or `None` when the job has no discovery run row. `settings_fingerprint` is the stored configuration of the `gap_discovery` run.
- `load_fast_path` also refuses a job with no stored decision, or with several.
- **Fixed after the live probe (EV-T11, 2026-12-12).** `load_fast_path` first matched the gap result whose `snapshot_id` equals `decision.final_snapshot_id`. On a live job, the gaps stage runs limitation reads and rebuilds the snapshot, so `gaps.snapshot_id` is a later snapshot (same corpus). This held in all 4 live jobs checked, so every real job was refused with "no single stored gap result matches".
  - The loader now selects the result by the exact key `gaps/literature.py` writes: `result:` + `stable_key(decision.idea, decision.final_snapshot_id)`. Engine 5 still starts from `gaps.snapshot_id`, where the candidates' evidence IDs live.
  - The fixture helper `store_fast_path` now writes that same key. In the frozen fixtures the two snapshot IDs are equal, so the stored keys are unchanged.
  - T03-12 covers the live case.

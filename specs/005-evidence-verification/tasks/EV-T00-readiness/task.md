# EV-T00 · Readiness review

**Depends on:** Engines 1–4 (fast path DF-T0..DF-T9) · **Status:** Done (2026-12-12). The owner approved EV-H and EV-L on 2026-12-12.

## Goal

Before any code is written, make sure the Engine 5 specs match the code they must reuse. Write down every gap found and turn each one into a build rule or a task.

## What was done

1. Read `spec.md`, `plan.md`, `tasks.md` and `verification.md` of Engine 5 against the code on `feature/engine-3` (`70d4692`). The code covers the shared contracts, `gaps/` (runner, decide, literature, reasoner, brief), `understanding/` (preliminary, on_demand, strategy_store), `acquisition/` (service, repository), `discovery/` (workflow, repository, ranking, contracts), `comparison/engine2_adapter.py`, the frozen `edge-latency-v1` and `edge-latency-comparison-v1` datasets, and the test helpers (`tests/comparison/seed.py`, `tests/test_gap_discovery.py`, `tests/test_decision_first_engine4.py`).
2. Recorded findings F1 to F7 and build rules EV-G to EV-N in [spec.md](../../spec.md#planning-review-2026-12-12).
3. Rewrote [plan.md](../../plan.md) with the reuse map, the call plan, the ledger keys and the layout.
4. Split the work into EV-T01 to EV-T11. Each task has a `task.md` and an `evaluation.md`.
5. Created the branch `feature/engine-5` from `feature/engine-3`.

## Decisions recorded

| Decision | Reason |
| --- | --- |
| No new SQLite tables (EV-M) | The strategy ledger and `discovery_attempts` already give reservation, replay and idempotent writes. A new table would be a shared migration. |
| Own strategies `verification`, `verification_screening` and `verification_on_demand` | F2, F3 and F6 call for them: one configuration per strategy, the time window counted from the first start, and exact call counting. |
| A fixed two-round loop, not LangGraph | Two fixed rounds and a deterministic controller replay more simply. `gaps/runner.py` already works this way. |
| Live probe moved from EV-T00 to EV-T11 | There is no critic round to measure until EV-T09 exists. |
| A new frozen dataset `engine5-critic-v1` (EV-T02) | `edge-latency-v1` has only one gap and cannot show refine, retain, the cross-candidate flip or caps. Expected outcomes are written before the logic. |

## Open for the owner

- **EV-H** (evidence policy): when retain and reject are allowed, the evidence tier, and early stopping.
- **EV-L** (cross-engine seams): `job_studies`, the merging of critic screening, `investigate_paper(strategy=)` and `run_studies`, all bound by the "same `input_digest`" invariant.
- Separately, and not needed for Engine 5: the `source_documents` migration (DF-T11).

## Done when

- [x] F1–F7 and EV-G–EV-N are recorded in `spec.md`.
- [x] `plan.md`, `tasks.md` and 11 task folders exist.
- [x] The branch `feature/engine-5` exists.
- [x] The owner has approved EV-H and EV-L (2026-12-12, recorded in `spec.md`).

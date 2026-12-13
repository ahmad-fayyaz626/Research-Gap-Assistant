# Engine 5 — implementation tasks

**Status (2026-12-12):** Implemented on branch `feature/engine-5` (not pushed or merged). EV-T00 to EV-T11 are done; the owner approved EV-H and EV-L on 2026-12-12. EV-T12 (evidence adjudication, EV-O) is implemented; the owner kept the budget unchanged (B-T12 option 1) and approved a second live validation set. The owner accepted D-T12-1 and approved EV-T13 (gap validity, consistency, replay versioning, study labels), which is implemented and verified offline; its controlled live validation awaits separate owner approval.

Every task has its own folder under [tasks/](tasks/), which holds two files:

- `task.md` — the goal, the inputs and outputs, the files touched, the design, what is out of scope, and the *done when* list.
- `evaluation.md` — the test cases with their IDs, the exact commands, the pass rule and a results table. Fill in the table when the task is done.

## The loop for every task

Follow [DEVELOPER_GUIDE.md §5](../../DEVELOPER_GUIDE.md#5-how-to-work-spec-driven-development-with-an-ai-coding-agent):

1. Check the task's dependencies.
2. Read its `task.md`.
3. Close any spec gaps.
4. Write the tests from `evaluation.md`.
5. Implement.
6. Run the full suite.
7. Fill in `evaluation.md` and set the status here.
8. Commit with the task ID in the message.

Do not start a task whose rule is waiting for owner approval.

## Tasks (in dependency order)

| Task | Depends on | Deliverable | Pass condition (short) | Status |
| --- | --- | --- | --- | --- |
| [EV-T00 · Readiness review](tasks/EV-T00-readiness/task.md) | Engines 1–4 | Code review, the EV-G to EV-N rules, this plan, branch | EV-H and EV-L approved by the owner | Done (approved 2026-12-12) |
| [EV-T01 · Contracts and limits](tasks/EV-T01-contracts/task.md) | EV-T00 | `verification/contracts.py` | Each invariant is enforced, and each bad shape is rejected | Done 2026-12-12 |
| [EV-T02 · Frozen dataset `engine5-critic-v1`](tasks/EV-T02-dataset/task.md) | EV-T01 | `evaluation/datasets/engine5-critic-v1.json` with expected outcomes written before the logic | It loads and validates; expected outcomes cover all 4 outcomes, a refinement, a cross-candidate flip, an outage and caps | Done 2026-12-12 |
| [EV-T03 · Input loader and verification ledger](tasks/EV-T03-ledger/task.md) | EV-T01 | `verification/store.py` | Reads the fast-path result without a model; a call counter that spans strategies; idempotent writes; persisted time | Done 2026-12-12 |
| [EV-T04 · Critic study registry and shortlist seam](tasks/EV-T04-registry-seam/task.md) | EV-T03, **EV-L approved** | `registry.py`, `job_studies`, edits to the F1 readers and to `investigate_paper(strategy=)` | No change for jobs without Engine 5 data (same `input_digest`, all old tests pass); critic studies are visible to every reader | Done 2026-12-12 |
| [EV-T05 · Critic search and study-slot selection](tasks/EV-T05-search/task.md) | EV-T03, EV-T04 | `verification/search.py` | Write-ahead provider journal; coverage per source; EV-K dedupe; ≤ 10 per round; ≤ 45 in total; fair selection | Done 2026-12-12 |
| [EV-T06 · Ingestion of critic studies](tasks/EV-T06-ingest/task.md) | EV-T04, EV-T05 | `verification/ingest.py`, `screen_studies`, `run_studies` | New studies are screened (≤ 2 calls), admitted (limit 45), ≤ 2 full texts, indexed, a new `corpus_id`, the Engine 3 rebuild | Done 2026-12-12 |
| [EV-T07 · Critic calls and decision validator](tasks/EV-T07-critic/task.md) | EV-T01, EV-T03, **EV-H approved** | `verification/critic.py` | Both calls are reserved and replay with zero calls; the EV-05, EV-G and EV-H rules are enforced; tiers are labelled | Done 2026-12-12 |
| [EV-T08 · Revision chain and reconciler](tasks/EV-T08-reconciler/task.md) | EV-T07 | `verification/reconciler.py` | Refine creates a new revision that is rechecked; cross-candidate flips; early stop; finalize; `edge-latency-v1` trace | Done 2026-12-12 |
| [EV-T09 · Workflow controller, checks and CLI](tasks/EV-T09-workflow/task.md) | EV-T05, EV-T06, EV-T08 | `workflow.py`, `__main__.py` | 2 rounds end to end offline; ≤ 8 calls per round; ≤ 16 in total; replay makes 0 calls | Done 2026-12-12 |
| [EV-T10 · Crash replay and offline acceptance](tasks/EV-T10-acceptance/task.md) | EV-T09 | `test_replay.py` and the acceptance runs | EV-V01 to EV-V05 pass on `engine5-critic-v1` and `edge-latency-v1` | Done 2026-12-12 |
| [EV-T11 · Live probe and fixing EV-C](tasks/EV-T11-live/task.md) | EV-T10, **live approval** | Live runs on public topics | Measured calls and time, EV-C fixed, Milestone 7 recorded | Done 2026-12-12 |
| [EV-T12 · Evidence adjudication](tasks/EV-T12-adjudication/task.md) | EV-T11, **owner approval (EV-O)** | Adjudicate every reject and retain; fail closed; live revalidation | Unsupported decisions become `uncertain`; retention verified or provisional; EV-C unchanged | Implemented 2026-12-12; B-T12 decided (keep); validation set 2 recorded; D-T12-1 fixed; P-2 and the label correction approved and implemented in EV-T13 |
| [EV-T13 · Gap validity, consistency, replay versioning, study labels](tasks/EV-T13-gap-validity/task.md) | EV-T12, **owner approval (EV-O amendment)** | Gap form in the same adjudication call; consistency rule; rule-set pin with historical replay; study-label rule and label maps; dataset `engine5-adjudication-v2`; tracked audit tools | Reported findings never retained; inconsistent verdicts fail closed; recorded runs replay with 0 calls; no unresolved label in a new claim; EV-C unchanged | Implemented and verified offline 2026-12-12 (D-T13-1 resume defect found and fixed); two-pass live validation awaits owner approval |

The old EV-T00 ("a live probe first") moved to EV-T11. A critic round cannot be measured before it exists. Until EV-T11, the per-round numbers live in one place, `VerificationLimits`, so the probe can change them without touching any logic.

## Mapping to the requirements

| Requirement | Tasks that supply the evidence |
| --- | --- |
| EV-01 caps (2 rounds, 10 per round, 45 in total, calls, time) | EV-T01, EV-T05, EV-T09, EV-T10 |
| EV-02 assess first; dual-sided queries; filters | EV-T05, EV-T07 |
| EV-03 dedupe; shared pipeline | EV-T04, EV-T05, EV-T06 |
| EV-04 new corpus; rebuild; reassess all | EV-T06, EV-T08 |
| EV-05 Decision invariants and corpus membership | EV-T01, EV-T07 |
| EV-06 refinement chain and recheck | EV-T08 |
| EV-07 early stop | EV-T08, EV-T09 |
| EV-08 outage honesty | EV-T05, EV-T07, EV-T10 |
| EV-09 write-ahead and replay | EV-T03, EV-T05, EV-T09, EV-T10 |
| EV-A to EV-F (amendment), EV-G to EV-N (planning review) | As listed in each `task.md` |

Close Milestone 7 only when EV-T10 and EV-T11 are recorded in [verification.md](verification.md).

Test observed 1687-token response, over-limit rejection and replay. Confirm that screening limits do not change other stages.

Check the saved plant run, cold-start pacing, replay, oversized inputs, invalid plan, counterexample, unavailable providers, query caps and UI. Keep controlled fixtures separate from live jobs.

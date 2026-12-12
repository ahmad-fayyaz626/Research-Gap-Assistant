# EV-T09 · Workflow controller, checks and CLI

**Depends on:** EV-T05, EV-T06, EV-T08 · **Requirements:** EV-01, EV-04, EV-07, EV-09, EV-A, EV-C/EV-I, EV-N · **Status:** Not started

## Goal

Join the parts into the opt-in command. It runs at most 2 rounds, 8 calls per round and 16 in all. It prints one progress line per stage, and replays a finished job with zero calls.

```text
python -m research_gap.verification --database DB --session-id S --job-id J --storage DIR --vector-path DIR [--rounds 2] [--burst 5]
```

Standard output is the `VerificationResult` as JSON. Standard error carries one JSON line per stage: `{"stage": "plan", "round": 1, "calls": 1, "seconds": 13.2, ...}`.

## Controller (`verification/workflow.py`, `run_verification(...)`)

```text
input  = load_fast_path(repo)                              # EV-T03
if stored result exists: return it (0 calls)               # EV-N
if no candidates: store + return empty result (0 calls)    # EV-N
state  = reconciler.rebuild(ledger)                        # EV-T08
for r in 1..max_rounds while reconciler.next_round_allowed(state, ledger):
    plan      = critic.plan_round(...)                     # 1 call  (EV-T07)
    state     = reconciler.apply_plan(...)
    search    = search.run_round(...)                      # 0 calls (EV-T05)
    ingest    = ingest.run_round(...)                      # <=2     (EV-T06)
    checks    = run_round_checks(...)                      # <=4     (below)
    if checks ran: snapshot, data = rebuild()
    reassess  = critic.reassess_round(...)                 # 1 call  (EV-T07)
    state     = reconciler.apply_reassess(...)
    ledger.put(round:<r>:outcome, RoundOutcome)            # round commit marker
result = reconciler.finalize(...)                          # EV-T08
store + return result
```

## Checks (≤ 2 per round, 2 calls each)

- **Candidates for a check:** new studies of this round that have indexed full text (`gaps.decide.full_text_version`). Studies found by a counter query come first, then the selection order. At most `max_checks_per_round`.
- **Question:** the question of the revision whose query found the study.
- **Field:** `findings` for a study found by a counter query (what the study did or measured), and `limitations` for a study found by a supporting query (what the study states it left open). The answer is stored in Engine 3 under this field. Using the gap's own signal field (usually `limitations`) would file a counter-study's measured result as one of its limitations, and that would feed false limitation signals to Engine 4. (Changed while writing EV-T02, 2026-12-12.)
- **Purpose:** `"counterexample"` for counter-query studies, `"candidate"` otherwise.
- **Run with** `gaps.decide.run_checks(checks, data, investigate, budget)`, where `budget = min(2 * max_checks_per_round, remaining − 1)`. One call is kept for the reassessment.
- **`investigate`** wraps `investigate_paper(..., strategy="verification_on_demand")` with `EvidenceBudget(max_calls=min(calls, 2), max_iterations=1)`. That is exactly 2 calls per check (read and verify).
- **Write-ahead:** `round:<r>:checks` stores the check list before the first dispatch.
- A verified answer enters the next Engine 3 build as a verified claim, through the adapter (EV-T04). The reassessment then sees it as a verified alias. This is the only way a decision becomes `verified` tier for a new study.

## Budget enforcement

- Before every stage: `remaining = max_luna_calls − ledger.calls_used()`. Each stage gets `min(its cap, remaining)`, and the reassessment is always kept back (`remaining − 1`) until it runs.
- `elapsed()` (EV-T03) is checked before each dispatching stage. When `elapsed ≥ max_seconds`, the controller stops opening new stages and finalizes. A stage that has started is allowed to finish.
- A quota or payment stop (`StrategyStore` halt) means no further dispatch, then finalize.
- Only one analysis at a time: the work runs under `worker_slot`, so a second command gets `WorkerBusy`.

## CLI (`verification/__main__.py`)

- It mirrors `gaps/__main__.py`: the same lock file, `PassageIndex.persistent`, `AcquisitionService` with `PdfFetcher(core_key=...)`, the `field_settings(**RG_ENGINE2_SETTINGS)` settings and `OmniRouteExtraction.configured(..., qualified=True, burst=...)`.
- It refuses unless `billing_mode == "included_plan"`.
- It uses the **same settings** as the fast path, because `verification_on_demand` and `verification` are new strategies. The discovery providers come from the same factories that `jobs.worker --discover` uses. Credentials come from the environment and are never printed.
- `--rounds` may only lower `max_rounds` (1 or 2).
- Exit codes: 0 on success, 1 with `{"error": ...}` on `WorkerBusy` or `ValueError` (for example "run the fast path first").

## Files

- New: `src/research_gap/verification/workflow.py`, `src/research_gap/verification/__main__.py`
- New: `tests/verification/test_workflow.py`, `tests/verification/fakes.py` (if not already created)

## Out of scope

The interruption matrix and the formal acceptance run (EV-T10). Live runs (EV-T11). Integrating with the worker's `--full` mode (that is workflow-orchestration WO-T0x, later).

## Done when

- [ ] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [ ] `python -m research_gap.verification --help` works.
- [ ] `evaluation.md` and `tasks.md` are updated.

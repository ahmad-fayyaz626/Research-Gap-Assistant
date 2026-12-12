# EV-T09 · Workflow controller, checks and CLI

**Depends on:** EV-T05, EV-T06, EV-T08 · **Requirements:** EV-01, EV-04, EV-07, EV-09, EV-A, EV-C/EV-I, EV-N · **Status:** Done (2026-12-12)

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

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [x] `python -m research_gap.verification --help` works.
- [x] `evaluation.md` and `tasks.md` are updated.

**As built.**
- `run_verification(*, repo, model, settings, acquisition, index, index_config_key, providers, ranker, limits, progress, clock, wait, acquisition_seconds) -> VerificationResult`. One model and one settings object serve the critic, the screening and the checks, as in the CLI.
- **Starting point.** The gaps result's stored snapshot, and `load_comparison_input` of its corpus.
- **Ledger markers.** All are written once, and the first stored payload wins:
  - `round:<r>:opened` holds `calls_before` and is written when a round opens. On resume, an opened round continues even if the round 2 rule would now say no.
  - `round:<r>:checks` is written ahead of the first check.
  - `round:<r>:snapshot` pins the corpus and snapshot after the checks. A later rebuild may differ, because verified answers join the Engine 3 input.
  - `round:<r>:outcome` holds the `RoundOutcome`.
  - `result:<gaps key>` holds the `VerificationResult`.
- **Calls.**
  - Each round's calls are `calls_used() - calls_before`, capped at `max_calls_per_round`. The total is capped at `max_luna_calls`.
  - The plan gets `round_left - 1` and the checks `min(4, round_left - 1)`, where `round_left = min(round cap left, total left)`.
  - Screening runs with `max_luna_calls - 1`, so one call is always left for the reassessment.
- **Stops.**
  - Before each dispatching stage, `halted()` (the `StrategyStore` quota/payment errors, job-wide) and `elapsed() >= max_seconds` stop the run, which then finalizes. A started stage finishes.
  - The stop reason is one of `all_resolved`, `max_rounds`, `rounds_limit` (`--rounds 1`), `call_cap`, `time_limit`, `provider_quota` or `study_cap`.
  - The status is `partial` after a time or quota stop or when a critic call failed. Otherwise it is `complete`, or `empty` with no candidates.
- **Checks.**
  - `check_list` takes the round's new studies with indexed full text. Counter-query studies come first, then the selection order, up to `max_checks_per_round`.
  - The question is that of the revision whose query found the study (the counter hit first). The field is `findings` for a counter hit and `limitations` for a supporting hit.
  - The checks run through `gaps.decide.run_checks` and `investigate_paper(strategy="verification_on_demand")`, with `EvidenceBudget(max_calls=min(calls, 2), max_iterations=1)`.
- **Progress.** `ingest_round` gained an optional `progress` hook that prints screen, acquire, index and rebuild separately. Every stage's seconds are persisted with `record_stage`.
- **CLI.**
  - `settings_from_environment()` reads `RG_ENGINE2_SETTINGS`, the fast path's settings, and refuses unless `billing_mode == "included_plan"`.
  - `build(args, settings)` wires the index, acquisition and `OmniRouteExtraction` as `python -m research_gap.gaps` does, and the providers and `LocalEmbeddings` ranker as `jobs.worker --discover` does.
  - `--rounds` accepts 1 or 2.
  - The whole run holds `run_slot(database)`, a separate `<db>.verification-lock`, because `worker_slot` is not re-entrant and each stage write takes it briefly. A second run gets `WorkerBusy`, and the CLI exits 1.
  - `__main__` reads no credential itself. The adapters read them from the environment, and nothing prints them.

- **Added after the live probe (EV-T11, 2026-12-12).** Both critic calls pass a priority order: the newest round's critic studies by rank, then the gaps' examined studies, then earlier rounds' critic studies. Cited studies always come first, inside `run_critic`. In the reassessment the newest round's studies are the ones not yet judged. The left-out studies are stored in `RoundOutcome.critic_omitted` (`{stage: study IDs}`, empty by default, so stored outcomes still load) and appear as `omitted` in the progress line (T09-19).

# EV-T08 · Evaluation

**Test file:** `tests/verification/test_reconciler.py`. The tests feed validated `CriticDecision` sequences directly; snapshots come from `engine5-critic-v1` and `edge-latency-comparison-v1`.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T08-1 | **EV-V01 trace on `edge-latency-v1`.** Round 1 plan on `starting-v1` gives `search` (cites `reported-limitation` as support). The search adds the follow-up study, so the corpus becomes `expanded-v2`. The round 1 reassess gives `reject`, citing the follow-up evidence | Decision history for `gap-v1`: `uncertain` (`needs_search`) on starting-v1, then `reject` on expanded-v2. Final = reject on `final_corpus_id = expanded-v2`, conflicting evidence = `known-counterexample`'s quote. No round 2 |
| T08-2 | **EV-V02 refinement.** `rev-1` refined in round 1 | `Decision(refine)` on `rev-1`. `rev-2` has `previous_revision_id="rev-1"`, the same `gap_id` and the current corpus. `rev-2` has **no** decision until round 2 assesses it |
| T08-3 | Refine in round 2 (S6) | `rev-2` final = `uncertain` / `refined_without_recheck`. `rev-1`'s outcome is not inherited |
| T08-4 | **EV-V03 cross-candidate (S1, G5).** G5's own query found nothing; N1 found by G1's query contradicts G5 | G5 `reject` on the round 1 corpus, citing N1 evidence |
| T08-5 | **Early stop (S2).** G1 rejected and G2 retained and stopping in round 1 | Round 2 active = G3′ and G4 only. No queries for G1, G2 or G5 |
| T08-6 | A weak retain (1 abstract study) in round 1 | The gap stays active in round 2 |
| T08-7 | Plan-stage reject | The gap is resolved before search. Its queries are dropped from the round |
| T08-8 | Plan-stage refine | The new revision is searched in the same round. If the plan gave no queries for it, a keyword counter query is built from the refined question |
| T08-9 | Finalize re-stamping | Round 1 decisions are copied to `final_corpus_id` with stage `finalize` and `carried_forward`. Their evidence IDs still resolve (EV-05 is re-run) |
| T08-10 | Finalize when the budget ran out with G4 active | G4 `uncertain` / `budget_exhausted` |
| T08-11 | Finalize after a total outage (S5) | No `retain`. The affected gaps are `uncertain` / `search_outage` |
| T08-12 | The next-round rule | No round 2 when nothing is active, the calls left are fewer than 2, or there are 0 slots and every active revision has been searched |
| T08-13 | State rebuilt from the ledger after a restart equals the in-memory state | Equal (revisions, decisions, active, resolved, searched) |
| T08-14 | Replaying `put_many` for a reassessment | No duplicate revisions or decisions |
| T08-15 | `VerificationResult` built from the final state | Passes the EV-T01 validators (one final per gap, latest revision, `final_corpus_id`) |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_reconciler.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T08-1 to T08-15 pass, and the full suite passes. T08-1 to T08-4 also count as the EV-V01 to EV-V03 evidence in `verification.md`.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| | | | | |

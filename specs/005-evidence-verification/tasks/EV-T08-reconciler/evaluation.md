# EV-T08 · Evaluation

**Test file:** `tests/verification/test_reconciler.py`. The tests feed validated `CriticDecision` sequences directly; snapshots come from `engine5-critic-v1` and `edge-latency-comparison-v1`.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T08-1 | **EV-V01 trace on `edge-latency-v1`.** Round 1 plan on `starting-v1` gives `search` (cites `reported-limitation` as support). The search adds the follow-up study, so the corpus becomes `expanded-v2`. The round 1 reassess gives `reject`, citing the follow-up evidence | Decision history for `gap-v1`: `uncertain` (`needs_search`) on starting-v1, then `reject` on expanded-v2. Final = reject on `final_corpus_id = expanded-v2`, conflicting evidence = `known-counterexample`'s quote. No round 2 |
| T08-2 | **EV-V02 refinement.** `rev-1` refined in round 1 | `Decision(refine)` on `rev-1`. `rev-2` has `previous_revision_id="rev-1"`, the same `gap_id` and the current corpus. `rev-2` has **no** decision until round 2 assesses it |
| T08-3 | Refine in round 2 (S6) | `rev-2` final = `uncertain` / `refined_without_recheck`. `rev-1`'s outcome is not inherited |
| T08-4 | **EV-V03 cross-candidate (S1, G5).** G5's own query found nothing; N1 found by G1's query contradicts G5 | G5 `reject` on the round 1 corpus, citing N1 evidence. This runs through the real search, screening and ingestion. N1's "1.8 J" sentence is in its full text only and comes from the EV-T09 check, so in this test G1's reject cites N1's abstract sentence instead. EV-T10 runs S1 with the check |
| T08-5 | **Early stop (S2).** G1 rejected and G2 retained and stopping in round 1 | Round 2 active = G3′ and G4 only. No queries for G1, G2 or G5 |
| T08-6 | A weak retain (1 abstract study) in round 1 | The gap stays active in round 2 |
| T08-7 | Plan-stage reject | The gap is resolved before search. Its queries are dropped from the round |
| T08-8 | Plan-stage refine | The new revision is searched in the same round. If the plan gave no queries for it, a keyword counter query is built from the refined question |
| T08-9 | Finalize re-stamping | Round 1 decisions are copied to `final_corpus_id` with stage `finalize` and `carried_forward`. Their evidence IDs still resolve (EV-05 is re-run) |
| T08-10 | Finalize when the budget ran out with G4 active | G4 `uncertain` / `budget_exhausted`, both when G4 has no decision on `final_corpus_id` and when its `uncertain` decision is already on it (a finalize-stage copy adds the code). A weak retain stays a retain, and resolved gaps get no code. `--rounds 1` (`rounds_limit`) adds `not_reached`. After a natural end (`max_rounds`) nothing is added (S1's G4) |
| T08-11 | Finalize after a total outage (S5) | No `retain`. With both reassessments run, the finals equal the S5 expectation: all `uncertain`, and G2's retain is downgraded to `retain_without_counter_search` (the corpus never changed, so each reassessment is already on `final_corpus_id`). When the reassessment never ran, every gap is `uncertain` / `search_outage` |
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
| 2026-12-12 | EV-T08 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_reconciler.py" -v` | 18 / 18 OK | T08-1 to T08-15 (T08-10 has two tests), plus the EV-04 rule that a reassessment judges every active revision, and the S1 history and finals reachable without the EV-T09 check (G1's tier excepted) |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 569 tests — OK (skipped=4)` | 551 + 18 new |

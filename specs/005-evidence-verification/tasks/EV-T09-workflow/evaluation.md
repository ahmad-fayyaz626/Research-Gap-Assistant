# EV-T09 · Evaluation

**Test file:** `tests/verification/test_workflow.py`. The tests run the full controller on a seeded `engine5-critic-v1` job with scripted critic, screening and on-demand replies, frozen providers, a fake fetcher, the test index and a fake clock. The CLI is tested with `main([...])` and patched factories, never against the network.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T09-1 | **S1 end to end, 2 rounds** | The final outcomes match the S1 expected block (G1 reject verified, G2 retain, G3 → G3′ retain, G4 uncertain, G5 reject via N1). The comparison covers the revision, outcome, tier, stop flag, reason codes and decisive studies of every gap. A verified citation quotes its passage cut at a fixed length, so the frozen sentence must be contained in it, and new studies are compared as sets. It also covers the per-round query counts, attempted studies, full texts, checks and early stops, plus 12 attempted, 33 slots left and 8 calls |
| T09-2 | Calls per round and in total (S1) | Round 1 ≤ 8, round 2 ≤ 8, total ≤ 16. The totals equal `ledger.calls_used()` |
| T09-3 | Stage order | Progress lines appear in order: plan, search, screen, acquire, index, rebuild, check, reassess (per round), then finish |
| T09-4 | **Replay** of a finished job | 0 model calls, 0 provider calls, and identical JSON output |
| T09-5 | No candidates (`GapDiscoveryResult.status == "empty"`) | `status="empty"`, 0 calls, and no round |
| T09-6 | Fast path not run | Exit 1, `{"error": "run the fast path first"}` |
| T09-7 | Checks: 3 new full-text studies in a round | 2 checks, 2 calls each, counter-query studies first. A third check is never dispatched |
| T09-8 | Budget left = 3 before checks | 1 check (2 calls), and 1 call is kept for the reassessment |
| T09-9 | Total cap: a fake ledger already holds 15 Engine 5 calls | Only the reassessment (1 call) runs, then finalize. Never 17. *As tested:* `max_luna_calls=1`, which gives the same arithmetic (1 call left). Counting pre-existing rows of all three strategies is covered by EV-T03 (T03-6) |
| T09-10 | Time cap: the fake clock passes `max_seconds` after round 1 | Round 2 is not opened. Finalize gives `uncertain` / `budget_exhausted` for the active gaps. G3′, refined in round 1's reassessment, is `refined_without_recheck` (EV-T08 rule 6). The status is `partial` |
| T09-11 | Quota stop (a settled `provider_quota_or_rate_limit` row) | No further dispatch. Finalize |
| T09-12 | `--rounds 1` | Only round 1. The active gaps end `uncertain` (`not_reached`), and G3′ is `refined_without_recheck`. The stop reason is `rounds_limit` |
| T09-13 | `--rounds 3` | Rejected by the parser |
| T09-14 | Second concurrent invocation | `WorkerBusy`, exit 1 |
| T09-15 | The `billing_mode` is not `included_plan` | Refused, as in the fast path |
| T09-16 | The fast-path results after Engine 5 | The stored `DecisionResult` and `GapDiscoveryResult` are byte-identical to before (EV-N) |
| T09-17 | Engine 3 snapshot of the final corpus | It contains the new studies. Every final decision's evidence IDs resolve in it |
| T09-18 | Nothing secret in the output | The CLI output and progress lines contain no key values and no `.env` content |
| T09-19 | Critic calls in a round whose brief cannot fit (found live in EV-T11) | The workflow passes the priority order: cited studies (always kept), then the newest round's critic studies by rank, then the gaps' examined studies, then earlier rounds' critic studies. The left-out studies are reported per stage in `RoundOutcome.critic_omitted` and in the `plan`/`reassess` progress lines |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_workflow.py" -v
.\.venv\Scripts\python -m research_gap.verification --help
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T09-1 to T09-19 pass, `--help` works, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T09 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_workflow.py" -v` | 19 / 19 OK | T09-1 to T09-18, plus the brief rule test (a check must not hide a study's other abstract statements) |
| 2026-12-12 | same | `python -m research_gap.verification --help` | Usage printed | `--rounds {1,2}` |
| 2026-12-12 | same | `unittest discover -s tests/verification -t tests` | 138 OK | All Engine 5 tests after the brief rule and the ingest progress hook |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 607 tests — OK (skipped=4)` (run together with EV-T10's 19 tests) | 569 + 19 new |
| 2026-12-12 | EV-T11 fixes on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_workflow.py" -v` | 21 / 21 OK; full suite `Ran 613 tests — OK (skipped=4)` | T09-19 (2 tests) added after the live probe |

# EV-T09 · Evaluation

**Test file:** `tests/verification/test_workflow.py`. The tests run the full controller on a seeded `engine5-critic-v1` job with scripted critic, screening and on-demand replies, frozen providers, a fake fetcher, the test index and a fake clock. The CLI is tested with `main([...])` and patched factories, never against the network.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T09-1 | **S1 end to end, 2 rounds** | The final outcomes match the S1 expected block (G1 reject verified, G2 retain, G3 → G3′ retain, G4 uncertain, G5 reject via N1) |
| T09-2 | Calls per round and in total (S1) | Round 1 ≤ 8, round 2 ≤ 8, total ≤ 16. The totals equal `ledger.calls_used()` |
| T09-3 | Stage order | Progress lines appear in order: plan, search, screen, acquire, index, rebuild, check, reassess (per round), then finish |
| T09-4 | **Replay** of a finished job | 0 model calls, 0 provider calls, and identical JSON output |
| T09-5 | No candidates (`GapDiscoveryResult.status == "empty"`) | `status="empty"`, 0 calls, and no round |
| T09-6 | Fast path not run | Exit 1, `{"error": "run the fast path first"}` |
| T09-7 | Checks: 3 new full-text studies in a round | 2 checks, 2 calls each, counter-query studies first. A third check is never dispatched |
| T09-8 | Budget left = 3 before checks | 1 check (2 calls), and 1 call is kept for the reassessment |
| T09-9 | Total cap: a fake ledger already holds 15 Engine 5 calls | Only the reassessment (1 call) runs, then finalize. Never 17 |
| T09-10 | Time cap: the fake clock passes `max_seconds` after round 1 | Round 2 is not opened. Finalize gives `uncertain` / `budget_exhausted` for the active gaps |
| T09-11 | Quota stop (a settled `provider_quota_or_rate_limit` row) | No further dispatch. Finalize |
| T09-12 | `--rounds 1` | Only round 1. The active gaps end `uncertain` (`not_reached`) |
| T09-13 | `--rounds 3` | Rejected by the parser |
| T09-14 | Second concurrent invocation | `WorkerBusy`, exit 1 |
| T09-15 | The `billing_mode` is not `included_plan` | Refused, as in the fast path |
| T09-16 | The fast-path results after Engine 5 | The stored `DecisionResult` and `GapDiscoveryResult` are byte-identical to before (EV-N) |
| T09-17 | Engine 3 snapshot of the final corpus | It contains the new studies. Every final decision's evidence IDs resolve in it |
| T09-18 | Nothing secret in the output | The CLI output and progress lines contain no key values and no `.env` content |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_workflow.py" -v
.\.venv\Scripts\python -m research_gap.verification --help
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T09-1 to T09-18 pass, `--help` works, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| | | | | |

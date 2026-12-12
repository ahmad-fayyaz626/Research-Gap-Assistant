# EV-T03 · Evaluation

**Test file:** `tests/verification/test_store.py`. The tests use a temporary SQLite job seeded with stored `@decision` and `@gaps` plans (built from `engine5-critic-v1` or from a minimal `GapDiscoveryResult`).

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T03-1 | `load_fast_path` on a job with stored decision and gaps | Returns both results unchanged. Makes no model object or network call, needs no `.env`, and creates no new `engine2_strategy_runs` row |
| T03-2 | A job without `@gaps` | `ValueError("run the fast path first")` |
| T03-3 | Two `@gaps` results (two snapshots) | The one matching `decision.final_snapshot_id` is chosen. With no match, a clear error |
| T03-4 | Another job's results in the same database | Never returned (scope) |
| T03-5 | `put` twice with different payloads | The first payload wins, and both calls return it |
| T03-6 | `put_many`, with a failure injected on the third row | No row of the batch is written (one transaction) |
| T03-7 | `calls_used` with rows in `verification` (settled), `verification_screening` (failed) and `verification_on_demand` (pending), plus rows in `on_demand` and `decision` | Counts only the 3 Engine 5 rows. The pending row counts |
| T03-8 | `calls_used` after reopening (simulated restart) | Same count. Pending rows that became `unresolved` still count |
| T03-9 | `elapsed` with a fake clock: record 30 s and 40 s, reopen, advance 5 s | 75 s |
| T03-10 | The ledger opened with a different `settings` | `"resume with the same strategy configuration"` |
| T03-11 | The stored discovery filters (date range and language) are returned | Equal to those in `discovery_runs.request` |
| T03-12 | The gaps stage rebuilt the snapshot after its limitation reads (found live in EV-T11): the stored `@gaps` result's `snapshot_id` differs from `decision.final_snapshot_id` | The result stored under `result:` + `stable_key(idea, decision.final_snapshot_id)`, the key `gaps/literature.py` writes, is chosen. Its own `snapshot_id` (the post-read snapshot) is kept as Engine 5's starting snapshot |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_store.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T03-1 to T03-12 pass, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T03 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_store.py" -v` | 12 / 12 OK | T03-1 to T03-11, plus a check that the ledger configuration equals the one `structured_call` derives for revision `verification-v1` |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 486 tests — OK (skipped=4)` | 474 + 12 new; no existing test changed |
| 2026-12-12 | EV-T11 fix on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_store.py" -v` | 13 / 13 OK; full suite `Ran 608 tests — OK (skipped=4)` | T03-12 added after the live probe; T03-3 unchanged and passing |

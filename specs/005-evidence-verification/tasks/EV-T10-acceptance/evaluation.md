# EV-T10 · Evaluation

**Test files:** `tests/verification/test_replay.py` (P1–P11), `tests/verification/test_acceptance.py` (EV-V01–EV-V05, EV-05 audit)

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T10-P1 … T10-P11 | One test per interruption point (see `task.md`) | The resumed run equals the uninterrupted run in the listed properties. Calls ≤ uninterrupted + 1 and ≤ 16. No duplicate rows |
| T10-V01 | S1 and the `edge-latency-v1` trace | As EV-V01 |
| T10-V02 | S1-G3 and S6 | As EV-V02 |
| T10-V03 | S1-G5 | As EV-V03 |
| T10-V04 | S2, S3 and S4 | As EV-V04 |
| T10-V05 | S5 | As EV-V05 (outage part) |
| T10-A1 | EV-05 audit over every run | Zero violations |
| T10-A2 | Back compatibility: `--fixture` and `--discover` worker tests, plus the fast-path replay | Unchanged and passing |
| T10-A3 | Determinism: run S1 twice on fresh databases | Identical `VerificationResult` JSON, except for the elapsed seconds |

## Counting duplicates (helper used by the tests)

```sql
SELECT study_id, count(*) FROM study_attempts WHERE session_id=? AND job_id=? GROUP BY study_id HAVING count(*) > 1;
SELECT document_id, operation, count(*) FROM engine2_strategy_plans
 WHERE session_id=? AND job_id=? AND strategy='verification' GROUP BY 1, 2 HAVING count(*) > 1;
```

Both queries must return no rows. The primary keys already forbid duplicates. The tests also compare row **counts** with the uninterrupted run.

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

Every case passes, the full suite passes, and EV-V01 to EV-V05 are recorded in `verification.md`.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| | | | | |

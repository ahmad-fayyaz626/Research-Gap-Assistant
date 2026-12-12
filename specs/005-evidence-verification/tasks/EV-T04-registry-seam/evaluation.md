# EV-T04 · Evaluation

**Test file:** `tests/verification/test_registry.py`. The existing suites `tests/comparison/*`, `tests/test_decision_first_*` and `tests/test_on_demand.py` are the regression proof.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T04-1 | **Digest invariance.** Seed a fast-path job (`seed_scenario` or `engine5-critic-v1`). Compute `load_comparison_input(c0).input_digest` before the code change (fixture constant) and after it, with no critic data | Identical |
| T04-2 | Register critic studies, then compute the digest of `c0` again (c0 has no critic documents) | Identical to T04-1 (F7) |
| T04-3 | `job_studies` with no critic rounds | Equals `discovery.selected` |
| T04-4 | `job_studies` after rounds 1 and 2 | The shortlist, then round 1, then round 2, in rank order. Replaying `register` does not duplicate |
| T04-5 | Registering a study whose ID is already on the shortlist | Raises |
| T04-6 | `load_preliminary_profiles` with no critic screening | Byte-equal JSON to the stored fast-path result |
| T04-7 | `load_preliminary_profiles` with critic screening for N1 and N2 | Contains the fast-path papers plus N1 and N2. The fast-path papers are unchanged. `unscreened_study_ids` is unchanged |
| T04-8 | `resolve_abstract_span` for a critic study's abstract span | `True` for an exact span; `False` for a shifted one |
| T04-9 | `investigate_paper(..., strategy="verification_on_demand")` on a critic study with indexed full text (scripted model) | Ledger rows are under `verification_on_demand`. The result is stored. Re-running makes zero calls |
| T04-10 | `investigate_paper` with the default strategy | Rows under `on_demand`, exactly as before (existing `test_on_demand.py`) |
| T04-11 | The Engine 3 adapter on a corpus that holds a critic study with screening and a verified `verification_on_demand` answer | The study row has its title, its `abstract_stated` observations and the verified claim. There is no `title_unavailable` diagnostic for it |
| T04-12 | `AcquisitionService.run(discovery, ...)` | Same outcomes as before (existing acquisition tests) |
| T04-13 | `run_studies(critic_studies, limit=45)` when 44 studies have been attempted | Admits 1, then reports `cap_reached`. It never exceeds 45 |
| T04-14 | The fast-path replay (`run_fast_path` a second time) on a job that now has critic data | Zero model calls, and the same `DecisionResult` |
| T04-15 | Full regression | `python -m unittest discover -s tests -v`: everything passes; existing test files are not modified (`git diff --stat tests/` shows only new files) |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_registry.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
git diff --stat -- tests/   # existing test files must not appear
```

Optional, read-only, on a **copy** of a live job database: compute `input_digest` for the fast-path corpus on `feature/engine-3` and on this branch, and record both.

## Pass rule

T04-1 to T04-15 pass, and no existing test file changed.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| | | | | |

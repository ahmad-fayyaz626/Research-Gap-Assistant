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
| T04-12 | `AcquisitionService.run(discovery, ...)` | Same outcomes as before (existing acquisition tests). With a committed critic document, `run` still reports the fast path's corpus (F8) |
| T04-13 | `run_studies(critic_studies, limit=45)` when 44 studies have been attempted | Admits 1, then reports `cap_reached`. It never exceeds 45 |
| T04-14 | The fast-path replay on a job that now has critic data. There is no offline harness that runs `run_fast_path` on a real database, so the test checks the three parts that decide the replay: the acquisition corpus, the Engine 3 snapshot (`replayed=True`) and the stored decision and gaps. A full `run_fast_path` replay is part of EV-T10 | The same corpus, snapshot and `DecisionResult`, with no fetch |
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
| 2026-12-12 | EV-T04 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_registry.py" -v` | 14 / 14 OK | T04-1 to T04-14. T04-1 compares against constants computed on `630168e` before any change, with the session and job IDs fixed: digest `ce341684…631d`, snapshot `a3611873…6886` |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 500 tests — OK (skipped=4)` | T04-15: 486 + 14 new. `git status` shows no modified file under `tests/`, only new files |
| 2026-12-12 | same | Read-only digest check on **copies** of three live job databases (`live-dft9-1a`, `live-dft9-3b`, `live-df12`), old code from a worktree at `3d5f211` against the new code | Identical | For every pinned fast-path corpus, the `input_digest` and the SHA-256 of `load_preliminary_profiles` are the same under both: `00cd7947…`, `90d6be26…`, `86f5bf55…`. No network, no model, no write to the originals |

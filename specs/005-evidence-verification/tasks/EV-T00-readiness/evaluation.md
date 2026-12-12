# EV-T00 · Evaluation

## Checks

| ID | Check | How | Pass rule |
| --- | --- | --- | --- |
| T00-1 | Every reuse claim in `plan.md` §2 names a function that exists | Search the code for each named symbol (`structured_call`, `build_brief`, `run_checks`, `investigate_paper`, `AcquisitionRepository.admit`, `ComparisonEngine.run`, `load_comparison_input`, `study_groups`, `eligibility`, `PassageIndex.index`) | Every one is found |
| T00-2 | Each finding F1–F7 points to real code | Read the cited lines | Each finding can be reproduced from the code |
| T00-3 | Every EV-01 to EV-09 requirement maps to at least one task | The mapping table in `tasks.md` | No requirement is missing |
| T00-4 | Nothing in the plan changes `contracts.py`, `jobs/`, `pyproject.toml` or the SQLite schema | Read `plan.md` §3 | Confirmed |
| T00-5 | The offline suite is green on the starting commit | `.\.venv\Scripts\python -m unittest discover -s tests -v` | 450 OK, 4 skipped (as recorded for `70d4692`) |

## Results

| Date | Check | Result | Note |
| --- | --- | --- | --- |
| 2026-12-12 | T00-1 | Pass | All the symbols were found while reading the code |
| 2026-12-12 | T00-2 | Pass | F1: `preliminary.py:151,551`, `on_demand.py:317`, `engine2_adapter.py:273`, `service.py:89`. F2: `preliminary.py:443-457,517-526`. F3: `strategy_store.py:62,195`. F4: `ranking.py:149-156`. F5: `discovery/repository.py:50-51`. F6: `strategy_store.py:183,197`. F7: `engine2_adapter.py:314-321` |
| 2026-12-12 | T00-3 | Pass | See `tasks.md` |
| 2026-12-12 | T00-4 | Pass | — |
| 2026-12-12 | T00-5 | Pass | Rerun on `feature/engine-5` (code = `70d4692`, docs only changed): `Ran 450 tests in 216.287s — OK (skipped=4)` |

## Sign-off

- [x] The owner approved EV-H (date: 2026-12-12).
- [x] The owner approved EV-L (date: 2026-12-12).

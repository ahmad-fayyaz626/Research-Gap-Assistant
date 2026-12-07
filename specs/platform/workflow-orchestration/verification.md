# Workflow Orchestration — verification and handoff

**Status:** Planned. Implementation and tests have not run.

## How Workflow Orchestration works

```text
FastAPI saves session/job -> Worker acquires worker_slot & records InferenceDisclosure
  -> LangGraph Stage Loop (checks committed stage in SQLite before running each engine)
     [Discovery -> Acquisition/RAG -> Understanding -> Comparison -> Gaps -> Verification -> Reporting]
  -> Shared BudgetLedger reserves before every call and commits stage checkpoints in SQLite
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| WO-V01 · Stage checkpoint resume | Killing the worker subprocess after Engine 2 and restarting skips Discovery, Acquisition, and Engine 2, resuming at Engine 3 with unchanged prior counts. | WO-02, WO-04 |
| WO-V02 · Global budget cutoff | Hitting token or `45`-study cap halts further external calls cleanly, converts unresolved gaps to `uncertain`, and completes `reporting`. | WO-03, WO-04, WO-06 |
| WO-V03 · Clarification clock & disclosure | `600s` clarification pause adds `0s` to execution deadline; `InferenceDisclosure` accurately reports local vs hosted model and providers. | WO-04, WO-05 |
| WO-V04 · Migration & compatibility | `JobRepository.initialize()` upgrades a Milestone 3 DB cleanly; all `test_job_lifecycle.py` and `tests/discovery/` tests pass unmodified. | WO-01, WO-07 |

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit/revision, commands, and pass/fail counts recorded here.
- [ ] `worker_slot` exclusivity verified across `--fixture`, `--discover`, and `--full`.
- [ ] Limitations recorded before closing integration PR.

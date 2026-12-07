# Engine 3 — verification and handoff

**Status:** Planned. Implementation and tests have not run.

## How Engine 3 works

```text
Validated PaperProfiles (SQLite, scoped to corpus_id)
  -> Deterministic / validated label normalization (originals preserved)
  -> Matrix (1 row per unique study_id) + NetworkX MultiDiGraph (passage-backed edges)
  -> Distinct-study support counts + comparable ConflictPair detection
  -> Atomic SQLite snapshot keyed by (job_id, corpus_id) for Engine 4 & Engine 5
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| RC-V01 · Preprint single-counting | Linked preprint + published `benchmark` profiles yield `1` matrix row and `1` support count while preserving exact `version_id`s per cell and edge. | RC-01 |
| RC-V02 · Normalization fidelity | Equivalent aliases group under one canonical label for aggregation while exact `original_values` remain visible; distinct variants (`ResNet-50` vs `101`) do not merge. | RC-02 |
| RC-V03 · Evidence-backed graph | Every NetworkX factual edge references non-empty `evidence_ids` inside `corpus_id`; `unreported`, `insufficient_evidence`, and `unavailable` cells create zero factual edges. | RC-03, RC-04 |
| RC-V04 · Conflict surfacing | `edge-latency-v1` comparison surfaces the conflict between `benchmark` (`explicit_negative`) and `counterexample` (`supported`) with both `evidence_ids`. | RC-05 |
| RC-V05 · Corpus evolution & replay | Rebuilding on `expanded-v2` preserves `starting-v1` snapshot intact; replaying `(job_id, starting-v1)` returns identical output with zero duplicate edges or model calls. | RC-06, RC-07 |

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit/revision, commands, and pass/fail counts recorded here.
- [ ] `ComparisonSnapshot` reviewed and signed off by Engine 4, Engine 5, and Dashboard owners.
- [ ] `networkx` dependency addition in `pyproject.toml` reviewed before merge.
- [ ] Limitations recorded before closing Milestone 6a.

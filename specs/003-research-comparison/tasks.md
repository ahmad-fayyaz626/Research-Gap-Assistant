# Engine 3 — implementation tasks

**Status:** RC-T00 (documentation) is applied and awaiting review. RC-T01a (contracts and schema) is complete with 41 passing tests ([run log](verification.md#run-log)). RC-T01b is complete: the three evaluation datasets were reviewed and frozen on 2026-12-11 ([dataset-review.md](dataset-review.md)); `seed.py`, the Engine 2 adapter, the claim gate and the contract relaxations pass 83 Engine 3 tests, and all 14 Engine 2-shaped scenarios match their frozen tiers ([run log](verification.md#run-log)). RC-T02 is complete: merge precision is 1.000 on `engine3-normalization-labels-v1` (23 merges, 45 hard negatives distinct), and every expected entity edge and conflict context in the scenarios has its anchored labels (120 Engine 3 tests). RC-T03 is complete: the golden matrix is exact for both `edge-latency-comparison-v1` corpora and all 23 scenarios through every listed loader, and unknown summaries match (156 Engine 3 tests). RC-T04 is complete: golden edges, nodes and support counts are exact for both corpora and all 23 scenarios. `networkx>=3.2,<4` was added at the owner's request and approved by the owner on 2026-12-11. RC-T05 is complete: golden conflicts are exact (`starting-v1` 0 pairs, `expanded-v2` one `coverage_contrast`, all 23 scenarios), with 203 Engine 3 tests passing. RC-T06 is complete: all 14 frozen gap checks and 9 aggregation cases match, every invariant catches a planted violation, replay makes zero writes, and the CLI runs end to end (241 Engine 3 tests). Next: RC-T07 (evaluation harness; the real-data audit needs OmniRoute set up and a completed Engine 1/2 job).

Tasks run in this order. The [final plan](final_plan.md) (§10) gives the full test list for each task. After every task, run the full offline suite and record the result in [verification.md](verification.md):

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

All tests use `unittest` and live in `tests/comparison/`.

| Task | Depends on | Deliverable | Key tests | Done when |
| --- | --- | --- | --- | --- |
| RC-T00 · Documentation | — | Amend `spec.md`, `plan.md`, `tasks.md`, `verification.md` and `README.md` to match the final plan; link the readiness report and final plan; list the planned datasets in `evaluation/datasets/README.md`. | Review | Documents match the final plan |
| RC-T01a · Contracts and schema | RC-T00 | `comparison/contracts.py`, `comparison/repository.py` (schema, insert, reads), `tests/comparison/__init__.py` | `test_contracts.py`: `GraphEdge` rejects empty evidence; factual cells need verified claims; unknown cells reject claims, evidence and values; a conflict within one study is rejected; `contradiction_asserted` must be `False`. `test_repository.py`: migration on a fresh database and on a copy of an existing Engine 2 schema; duplicate `snapshot_id` is a no-op; `sequence` increments; the foreign key rejects an unknown corpus; no `UPDATE` is issued. | Tests pass |
| RC-T01b · Datasets, adapter and gate | RC-T01a | Author, review and freeze the expected outputs of the three datasets **first**; then `tests/comparison/seed.py`, `comparison/engine2_adapter.py`, `comparison/claim_gate.py` | `test_engine2_adapter.py`: slice and index-passage citations resolve; a one-character offset change is rejected; missing stored record, wrong `config_key` and profile identity mismatch go to `audit_only`; corpus membership filtering; a corpus document without a source raises; a version mismatch gives two `VersionInput`s; title fallback; **no-write test** (row counts and file hash unchanged); `input_digest` stable across loads and processes. `test_claim_gate.py`: every gate rule; handoff discrepancy recorded; challenged negative flagged. | Tests pass; datasets frozen |
| RC-T02 · Normalizer | RC-T01b | `comparison/aliases.py`, `comparison/normalizer.py` | `canonical_key` variants; every hard negative in `engine3-normalization-labels-v1` stays distinct; an alias entry merging ResNet-50/101 is rejected at load; aliases stay within their dimension; `raw` is byte-preserved; an unanchored label gives no entity; a fake proposal that breaks the guard is dropped; `DisabledNormalizer` makes zero calls. | Merge precision 1.000 on the labeled set |
| RC-T03 · Matrix | RC-T02 | `comparison/matrix.py` | Every row of the status mapping; edge-latency rows and statuses for both corpora; primary/duplicate claims for `benchmark` v1/v2; scored/acquired folding; `cross_version_tension`; metadata-only gives `unavailable`; unknown summary counts. | Golden matrix exact |
| RC-T04 · Graph and counts | RC-T03; team approval of `networkx` | `comparison/graph.py`; add `networkx>=3.2,<4` to `pyproject.toml` (coordinated shared-file change) | Edges only from verified claims; a rejected edge is logged and siblings survive; the explicit-negative entity-edge rule; on-demand claims give claim edges only; two versions count as one study; query helpers; the NetworkX graph equals the edge table. | Golden edges and counts exact |
| RC-T05 · Conflicts | RC-T04 | `comparison/conflicts.py` | `starting-v1` gives 0 pairs; `expanded-v2` gives exactly one `coverage_contrast` with both versions and evidence; different benchmarks give none; `finding_polarity_opposition` sets `requires_review`; `context_complete` flags; no pair within one study; "median inference latency" vs "latency" gives no pair. | Golden conflicts exact |
| RC-T06 · Engine, gaps, replay, CLI | RC-T01a–T05 | `comparison/gaps.py`, `comparison/invariants.py`, `comparison/engine.py`, `comparison/__main__.py` | `test_gaps.py`: handoff pass-through; acquired version gives `not_handoff_validated` and cannot establish a gap; two versions count as one study; `universal_absence` rejected. `test_comparison.py`: full build on both corpora; replay makes zero writes and zero calls; a new on-demand result gives a new `sequence` and the old payload is unchanged; an alias-table change gives a new snapshot; a mid-commit failure rolls back; an invariant violation aborts the commit; `WorkerBusy` when the lock is held; CLI `list-corpora`/`build`/`show` on a seeded database. | All tests pass |
| RC-T07 · Evaluation and verification | RC-T06 | `src/research_gap/comparison_evaluation.py`, `test_evaluation.py`, `evaluation/results/engine3-fixture-evaluation.json`; a real-data audit if a completed Engine 2 database copy is available; update `verification.md` | Harness metrics match hand computation on a tiny case. | Layers 1–3 meet every merge gate; definition of done met |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| RC-01 · Distinct-study counting, version folding, study identity | RC-T01b, RC-T03, RC-T04, RC-T06 |
| RC-02 · Anchored, guarded normalization preserving originals | RC-T02 |
| RC-03, RC-04 · Verified-claim gate, evidence-linked graph, unknown preservation | RC-T01a, RC-T01b, RC-T03, RC-T04 |
| RC-05 · Conflict kinds without asserted contradiction | RC-T05, RC-T06 |
| RC-06, RC-07 · Corpus-versioned, immutable snapshots and replay | RC-T01a, RC-T06 |
| Gap evidence boundary (decision F) | RC-T06 |
| Accuracy evaluation | RC-T07 |

Close Milestone 6a (comparison half) when the definition of done in the [final plan](final_plan.md) (§12) is met and recorded in [verification.md](verification.md).

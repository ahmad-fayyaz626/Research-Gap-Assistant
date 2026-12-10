# Engine 3 — implementation tasks

**Status:** Proposed. Implementation has not started.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| RC-T01 · Comparison contracts & SQLite schema | Engine 2 (`RU-T01`) | Define `comparison/contracts.py` (enforcing `evidence_ids` on `GraphEdge` and unique `study_id` on `MatrixRow`) plus additive `comparison_snapshots`, `comparison_edges`, and `comparison_attempts` SQLite tables. | `test_contracts.py`, `test_comparison.py` |
| RC-T02 · Deterministic normalizer & alias rules | RC-T01 | Canonicalize strings and curated aliases while retaining `original_values`. Prove `"ResNet-50"` and `"ResNet-101"` stay distinct and invalid LLM merges are rejected. | `test_normalizer.py` |
| RC-T03 · Matrix assembly & preprint folding | RC-T01, RC-T02 | Fold multiple versions of a `study_id` into one `MatrixRow`, retain per-cell `version_id`, and emit explicit `unreported`, `insufficient_evidence`, and `unavailable` cells. | `test_matrix.py` |
| RC-T04 · NetworkX evidence graph & queries | RC-T01, RC-T03 | Construct typed `nx.MultiDiGraph` strictly from factual cells, reject edges lacking `evidence_ids`, compute distinct-study support counts, and expose graph query helpers. | `test_graph.py` |
| RC-T05 · Comparable conflict detector | RC-T03, RC-T04 | Detect studies sharing comparable normalized context with opposing polarities or contradictory findings (`ConflictPair`), preserving both sides' `version_id`s and `evidence_ids`. | `test_comparison.py` |
| RC-T06 · Corpus-versioned rebuild & replay | RC-T01–T05 | Wire `ComparisonEngine` end-to-end; verify rebuilding on `expanded-v2` updates counts/conflicts without mutating `starting-v1`, and replaying `(job_id, corpus_id)` is idempotent. | `test_comparison.py` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| RC-01 · Distinct-study counting & preprint merging | RC-T03, RC-T04, RC-T06 |
| RC-02 · Label normalization preserving originals | RC-T02 |
| RC-03, RC-04 · Evidence-linked graph & unknown preservation | RC-T01, RC-T03, RC-T04 |
| RC-05 · Comparable conflict detection | RC-T05, RC-T06 |
| RC-06, RC-07 · Corpus-versioned updates & replay safety | RC-T01, RC-T06 |

Close Milestone 6a after offline comparison tests, schema migration checks, and Engine 4 handoff validation pass and are recorded in [verification.md](verification.md).

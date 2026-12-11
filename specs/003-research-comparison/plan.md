# Engine 3 — Research Comparison implementation plan

**Status:** The Engine 3 owner approved decisions A–F on 2026-12-11. Cross-team sign-offs are pending ([verification.md](verification.md#sign-offs)). Implementation follows [tasks.md](tasks.md), one task at a time.

This page summarizes the [final implementation plan](final_plan.md). The final plan holds the full rules, contract fields and expected outputs, and is the reference when the two differ. The [readiness report](readiness-report.md) records the Engine 2 facts behind each choice.

## Delivery boundary

Engine 3 bridges [Engine 2's saved records](../002-research-understanding/spec.md) to [Engine 4's gap discovery](../004-gap-discovery/spec.md) and the dashboard reporting layer. [Engine 5](../005-evidence-verification/spec.md) can invoke it again whenever new studies advance the session's `CorpusSnapshot`. Engine 3 is stateless across runs except through immutable SQLite snapshots, so any corpus revision can be rebuilt deterministically. Offline tests use frozen datasets and Engine 2-shaped SQLite fixtures without live models.

Engine 3 never modifies Engine 2, the shared contracts in `src/research_gap/contracts.py`, or Engine 2's tables.

## Accuracy principles

1. **Fail closed.** A claim, citation or label that cannot be proven drops to a weaker tier. Nothing is promoted.
2. **No new facts.** Engine 3 never extracts claims or entities from free text.
3. **Under-merging beats over-merging.** Merging two distinct labels is a defect; missing an equivalence only costs recall.
4. **Unknown is never negative.** `unreported`, `insufficient_evidence` and `unavailable` never produce an edge, count, conflict side or absence claim.
5. **Version-exact provenance** on every cell, claim, edge and conflict.
6. **Determinism.** The same inputs and configuration give a byte-identical snapshot payload in any process.
7. **Expected outputs are written first**, reviewed and frozen before the code that produces them. Any change needs a new dataset ID.
8. **Pre-commit invariants** (INV-01 to INV-10, [verification.md](verification.md#invariants)) run on every snapshot; any violation aborts the commit.

## Libraries and layout

| Dependency | Use |
| --- | --- |
| Python standard library | Unicode canonicalization, `hashlib`, `json`, `sqlite3` transactions, stable sorting. |
| Pydantic (`research_gap.contracts.Contract`) | Frozen contracts with `extra="forbid"` that enforce evidence, status and polarity invariants. |
| NetworkX (`>=3.2,<4`, added in RC-T04 after team approval) | Typed `nx.MultiDiGraph` and deterministic queries (neighbors, co-occurrence, subgraphs). |
| `unittest` | All Engine 3 tests, in `tests/comparison/`. |

```text
pyproject.toml                               + networkx (RC-T04, coordinated change)
src/research_gap/comparison/
  __init__.py
  __main__.py                                CLI: list-corpora | build | show
  contracts.py                               Engine 3 contracts
  engine2_adapter.py                         read-only adapter + input_digest
  claim_gate.py                              verified / unverified / audit_only
  aliases.py                                 ALIAS_TABLE_V1 + digest + load-time guard
  normalizer.py                              canonical_key, alias mapping, anchored labels, LabelNormalizer
  matrix.py                                  version folding, status mapping, unknown summary
  graph.py                                   nodes/edges, MultiDiGraph, support counts, queries
  conflicts.py                               comparable context + conflict kinds
  gaps.py                                    GapCheck routing + distinct-study aggregation
  invariants.py                              pre-commit validator
  repository.py                              SQLite schema, commit, replay, reads
  engine.py                                  ComparisonEngine orchestration
src/research_gap/comparison_evaluation.py    offline accuracy harness (CLI)
tests/comparison/                            __init__.py, seed.py, test_*.py
evaluation/datasets/                         edge-latency-comparison-v1, engine3-normalization-labels-v1, engine3-scenarios-v1
evaluation/results/engine3-*.json            harness outputs
```

## Engine 2 adapter (decision A)

`load_comparison_input(repo, *, corpus_id, index_config_key) -> ComparisonInput` reads one corpus with SELECT statements and Engine 2's public read-only loaders. The caller holds `worker_slot`. The index configuration key comes from `evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json`, as in Engine 2's `handoff` stage.

- **Reads:** `corpus_snapshots`; the completed discovery view; `source_documents`; strategy C rows of `engine2_strategy_profiles`; on-demand result rows of `engine2_strategy_plans`; `engine2_strategy_slices` and `passages` for citations; `document_indexes`; `load_preliminary_profiles`; `load_paper_handoff`.
- **Never calls:** the `StrategyStore`, `StrategyAnalyst` or `PassageIndex` constructors, `AcquisitionRepository.summary()`, any `run_*` function, `prepare_full_text` or `investigate_paper`. These write rows or dispatch calls.
- **Identity:** the study key is `RankedStudy.id`; a profile is used only when its session, job, document, study and version match the source's acquired version; otherwise it is `audit_only`.
- **Versions:** each study has a `VersionInput` for the scored version (metadata, screening, `PaperHandoff`) and for the acquired version (source, profile, on-demand results), merged into one when they are the same version.
- **Citations:** strategy C citations resolve against analysis slices first, then index passages; on-demand citations resolve against index passages for the pinned key only. Each is checked with `resolve_hit`. Abstract screening spans resolve with `resolve_abstract_span` and are never factual.
- **`input_digest`** hashes the adapter revision, index key, corpus, sorted document IDs, every stored payload the adapter read, screening, discovery and handoff, using canonical JSON.

## Contracts

All contracts subclass `research_gap.contracts.Contract`, and collections are tuples in a deterministic order. The final plan (§6) lists every field.

| Contract | Key invariants |
| --- | --- |
| `CitedSpan` | `start < end`; `len(quote) == end - start`; `kind` is `analysis_slice`, `index_passage` or `abstract_span`. |
| `ClaimRecord` | `tier` is `verified`, `unverified` or `audit_only`, with reasons; `verified` requires every gate check and resolved citations. |
| `ScreeningObservation` | Abstract span only; never factual. |
| `VersionInput`, `StudyInput`, `ComparisonInput` | `handoff` only on the scored version; unique `version_id` and `study_id`. |
| `NormalizedLabel` | Non-empty `raw` and `canonical`; `rule` is `deterministic`, `alias_table` or `model_proposed`; anchored to a claim and evidence ID. |
| `MatrixCell` | Factual status needs a verified claim and evidence; unknown status needs no claims, evidence or values. |
| `MatrixRow`, `ComparisonMatrix` | All six fields per row; unique `study_id`. |
| `GraphNode`, `GraphEdge` | Edge `evidence_ids` has `min_length=1`; polarity is `supported` or `explicit_negative`. |
| `ConflictPair` | `kind` is `coverage_contrast` or `finding_polarity_opposition`; different studies; both evidence sets non-empty; `contradiction_asserted` is always `False`. |
| `GapCheck` | `strength` is `verified_basis`, `tentative`, `rejected` or `not_handoff_validated`; validator `paper_handoff` only on a scored version. |
| `SupportCount`, `UnknownSummary`, `ComparisonSnapshot` | Sorted unique study lists; `usage.model_calls == 0` in v1. |

## Processing rules

1. **Claim gate (decision B).** `verified` requires a `fully_supported` verdict, non-empty clause evidence, resolving citations, no `possible_conflicts`, and matching scope. Other verdicts are `unverified`; integrity failures are `audit_only`. Disagreements with the handoff's verified filter are recorded as handoff discrepancies. A negative contradicted by a verified on-demand result is marked `challenged`.
2. **Normalization (decision C).** `canonical_key` applies NFKC, case folding, dash cleanup and token splitting that keeps every digit. `ALIAS_TABLE_V1` is dimension-scoped and guarded by the numeric check. A label is used only if it is literally present in a verified claim's clause span. `DisabledNormalizer` is the only normalizer in v1.
3. **Matrix.** One row per study with a document in the corpus, displayed using the peer-reviewed or published version. A nine-row status mapping (final plan §7.3) turns Engine 2 states into cell statuses. Verified claims that duplicate each other across versions keep their own citations, with the published one primary. Opposite polarity within one study is `cross_version_tension`.
4. **Graph and counts.** Claim edges for every verified claim; entity edges for anchored labels; on-demand results give claim edges only; a negative entity edge needs a matching field. Support counts are `len(set(study_id))`.
5. **Conflicts (decision E).** `coverage_contrast` and `finding_polarity_opposition` between different studies with comparable anchored context; never within one study, from unknown cells, or by comparing magnitudes.
6. **Gap routing (decision F).** The scored version passes through `PaperHandoff.validate_gap`; a different acquired version returns `not_handoff_validated`. A gap is `established` only with at least two distinct studies at `verified_basis` and no rejection.

## Persistence and replay (decision D)

`config_digest` hashes the comparison, gate and conflict revisions, the alias-table digest and the normalizer identity. `snapshot_id = stable_key(session_id, job_id, corpus_id, input_digest, config_digest)`.

Additive tables, created with `CREATE TABLE IF NOT EXISTS` after `corpus_snapshots` exists:

| Table | Key and constraints |
| --- | --- |
| `comparison_snapshots` | `snapshot_id` primary key; unique on the five identity parts and on `(session, job, corpus, sequence)`; foreign key to `corpus_snapshots`; `payload` plus `payload_sha256`. |
| `comparison_rows` | `(snapshot_id, study_id)` |
| `comparison_edges` | `(snapshot_id, edge_id)`; polarity check; `json_array_length(evidence_ids) > 0` |
| `comparison_aliases` | `(snapshot_id, label_id)` |
| `comparison_conflicts` | `(snapshot_id, conflict_id)` |
| `comparison_attempts` | Reserved for a future approved normalizer; empty in v1. |

**Build flow:** take `worker_slot`; load the input; compute the digests; if `snapshot_id` exists, return the stored payload after checking its hash (zero writes, zero calls); otherwise classify, normalize and build; run the invariants; insert everything in one `BEGIN IMMEDIATE` transaction with the next `sequence`. Comparison tables never receive `UPDATE`, `DELETE` or `REPLACE`. Reads: `get(snapshot_id)`, `latest(...)` by `sequence`, and `history(...)`.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Unknown `corpus_id`, or a corpus document without a source row | `ValueError`; nothing is written. |
| Zero analyzed studies in the corpus | A valid coverage-only snapshot with `unavailable` or `insufficient_evidence` cells, `edges=()` and `conflicts=()`. |
| Claim fails the gate, or a citation does not resolve | The claim is kept as `unverified` or `audit_only` with reasons; no edge; sibling claims are unaffected. |
| Edge construction without evidence or from a non-verified claim | Rejected and recorded as a diagnostic; sibling edges survive. |
| Invariant violation | `ComparisonInvariantError`; nothing is written. |
| SQLite failure mid-commit | The transaction rolls back; a retry leaves no partial rows. |
| Another analysis holds the worker slot | `WorkerBusy`. |

Raw paper text stays out of logs. The CLI prints JSON to stdout, with quotes only in `show`.

## Testing and verification

Accuracy evaluation has four layers: faithfulness invariants, golden outputs, component accuracy on labeled sets, and a read-only real-data audit. The merge gates are in [verification.md](verification.md#merge-gates).

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
python -m research_gap.comparison_evaluation --suite fixtures --output evaluation/results/engine3-fixture-evaluation.json
```

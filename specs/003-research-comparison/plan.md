# Engine 3 — Research Comparison implementation plan

**Status:** Proposed for team review. Implementation has not started.

## Delivery boundary

Engine 3 bridges [Engine 2's paper profiles](../002-research-understanding/spec.md) to [Engine 4's gap discovery](../004-gap-discovery/spec.md) and the dashboard reporting layer. It is also invoked repeatedly by [Engine 5](../005-evidence-verification/spec.md) whenever new studies advance the session's `CorpusSnapshot`. Keep Engine 3 stateless across runs except through SQLite-committed `(job_id, corpus_id)` snapshots so any corpus revision can be rebuilt deterministically. Offline tests use frozen `PaperProfile` fixtures without live LLMs.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | Deterministic string/Unicode canonicalization, `collections`, `json`, `sqlite3` transactions, and stable sorting. |
| Pydantic | Enforce `evidence_ids` non-emptiness, polarity rules, and matrix/graph invariants at contracts. |
| NetworkX | Build typed `nx.MultiDiGraph` evidence graphs and execute deterministic structural/path queries (`neighbors`, co-occurrence, subgraphs). |
| Replaceable LLM interface | Optional structured alias-grouping backend (controlled/disabled in deterministic runs) behind a strict validation boundary. |
| `unittest` | Run normalizer, matrix folding, NetworkX edge-grounding, conflict detection, and corpus-evolution tests. |

```text
pyproject.toml                         add networkx dependency
src/research_gap/
  comparison/
    __init__.py
    contracts.py                       NormalizedLabel, MatrixCell, MatrixRow, GraphNode, GraphEdge, ConflictPair, ComparisonSnapshot
    normalizer.py                      deterministic canonicalizer, alias dictionary, optional validated LLM alias mapper
    matrix.py                          study-level MatrixRow folding (preprint/published) and unknown cell tracking
    graph.py                           NetworkX MultiDiGraph construction, invariant checks, and graph query helpers
    conflicts.py                       comparable context matching and conflict-pair detection
    repository.py                      SQLite tables for snapshots/edges and replay-safe commit by (job_id, corpus_id)
    engine.py                          orchestrates normalize -> matrix -> graph -> conflicts -> commit
tests/comparison/
  fixtures/                            multi-version, alias, unknown-field, and conflict PaperProfile bundles
  test_contracts.py                    GraphEdge evidence invariants and matrix status validation
  test_normalizer.py                   exact original preservation, alias merging, non-conflation of distinct versions/models
  test_matrix.py                       preprint/published 1-study folding and unreported/insufficient_evidence retention
  test_graph.py                        NetworkX node/edge types, passage provenance, graph query helpers
  test_comparison.py                   conflict detection, corpus advancement (v1 -> v2), and replay safety
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `NormalizedLabel` | `raw`, `canonical`, `dimension`, and `rule` (`deterministic`, `alias_table`, `model_proposed`). Rejects empty `raw` or `canonical`. |
| `MatrixCell` | `study_id`, `version_id`, `field`, `status` (`supported`, `explicit_negative`, `unreported`, `insufficient_evidence`, `unavailable`), `original_values`, `normalized_labels`, `evidence_ids`, and `examined_passage_ids`. Requires non-empty `evidence_ids` for factual statuses. |
| `MatrixRow` | `study_id`, `title`, `version_ids`, `availability`, `cells: dict[str, MatrixCell]`. Enforces unique `study_id` per matrix. |
| `GraphEdge` | `source_id`, `target_id`, `relation` (`ADDRESSES`, `USES_METHOD`, `EVALUATED_ON`, `MEASURES`, `REPORTS_FINDING`, `REPORTS_LIMITATION`), `study_id`, `version_id`, `corpus_id`, `polarity` (`supported`, `explicit_negative`), and `evidence_ids` (`min_length=1`). |
| `ConflictPair` | `dimension`, `normalized_context`, `study_a`, `study_b`, `version_a`, `version_b`, `evidence_a`, `evidence_b`, and `reason`. |
| `ComparisonSnapshot` | `session_id`, `job_id`, `corpus_id`, `rows`, `nodes`, `edges`, `support_counts` (distinct `study_id` counts), `conflicts`, `unknown_summary`, `normalizer_identity`, and usage counters. |

## Execution and persistence

1. **Load corpus-scoped profiles.** Read `CorpusSnapshot` for `corpus_id` in `session_id` and fetch all validated `PaperProfile`s whose `document_id` belongs to `corpus_id`, together with `Study`, `PaperVersion`, and `SourceDocument` coverage records.
2. **Normalize labels safely.** Run deterministic whitespace/case/punctuation normalization and curated alias mappings first. If optional LLM alias grouping is enabled and budget permits, reserve tokens in SQLite (`comparison_attempts`), request proposed equivalence groups over the distinct labels only (no raw paper quotes sent unless explicitly scoped), validate every mapping preserves `raw` verbatim, and drop invalid merges.
3. **Fold studies into the matrix.** Group profiles by `study_id`. For a preprint/published pair, merge observations under one `MatrixRow` preferring peer-reviewed extractions on direct field overlap while preserving both `version_id`s and distinct citations. Map `metadata_only` or failed analyses into explicit `unavailable` cells so coverage gaps remain visible.
4. **Build NetworkX graph and aggregate counts.** Emit typed `GraphNode`s and validated `GraphEdge`s into `nx.MultiDiGraph` strictly from `supported` and `explicit_negative` cells. Compute `support_counts` using `len({edge.study_id})` so multiple versions or passages from one paper count once. Run `detect_conflicts()` over comparable contexts (shared normalized `problem`/`dataset`/`metric`/`platform` with opposing polarities or contradictory findings).
5. **Commit atomically by `(job_id, corpus_id)`.** Persist `comparison_snapshots (job_id, corpus_id PRIMARY KEY, payload, created_at)` and `comparison_edges` in one SQLite transaction. On replay for the same `(job_id, corpus_id)`, return the committed snapshot directly without re-running normalization.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Zero successfully analyzed studies in corpus | Produce a valid coverage-only `ComparisonSnapshot` with `unavailable` matrix rows, `edges=()`, and `conflicts=()`; never invent factual edges. |
| Extraction lacks `evidence_ids` on factual status | Reject edge construction via `GraphEdge` validation, record diagnostic issue, and keep valid sibling cells intact. |
| Optional LLM normalizer fails or hits budget | Degrade cleanly to deterministic + alias-table canonicalization and record `normalizer_identity="deterministic_fallback"`. |
| SQLite transaction failure mid-commit | Roll back the `(job_id, corpus_id)` snapshot cleanly so retry leaves zero half-written edges. |

Keep raw private research text out of routine logs; if optional LLM alias clustering is active, document that only normalized/extracted field labels are transmitted.

## Testing and verification

Use frozen `PaperProfile` fixtures covering `edge-latency-v1`-equivalent pairs (`starting-v1` and `expanded-v2`), label variants (`"Pi 4"` vs `"Raspberry Pi 4B"`), distinct-model non-merges (`"ResNet-50"` vs `"ResNet-101"`), `unreported` / `insufficient_evidence` / `unavailable` cells, and replay after snapshot commit.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/comparison -v
```

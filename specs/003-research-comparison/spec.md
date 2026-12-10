# 003 — Research Comparison

**Status:** Proposed for team review.

The [Engine 2 developer handoff](../002-research-understanding/developer-guide.md#build-engine-3-against-these-contracts) describes the saved records, evidence retrieval, and version checks available for this integration.

## Start here

Engine 3 takes validated paper profiles from [Engine 2](../002-research-understanding/spec.md), normalizes equivalent terminology while keeping every paper's original wording intact, and builds both a study-level comparison matrix and a typed NetworkX evidence graph tied to an exact corpus snapshot. It also runs whenever [Engine 5](../005-evidence-verification/spec.md) commits newly verified studies so the entire comparison updates consistently. It does not extract claims from raw passages, search external APIs, or propose research gaps.

1. [Engine 2](../002-research-understanding/spec.md) produces validated per-paper `PaperProfile` records (`Extraction` fields and source coverage).
2. Milestone 6a builds the comparison matrix and evidence-linked NetworkX graph in Engine 3. Start with the [task list](tasks.md) once Engine 2's profile handoff (`RU-T01`) is ready, and follow the [plan](plan.md) for normalization, graph invariants, and SQLite persistence.
3. [Engine 4](../004-gap-discovery/spec.md) inspects Engine 3's matrix, graph, and conflict pairs to propose candidate research gaps.

**Outcome.** Given validated profiles for a specific `CorpusSnapshot`, produce a deterministic, replay-safe comparison matrix and NetworkX graph where every study counts at most once (even when both preprint and published versions appear), every factual edge cites verified passages, unknown cells stay visibly unknown, and comparable conflicting findings are surfaced clearly.

## Scope and boundaries

This feature delivers the comparison half of Milestone 6 in the [roadmap](../../ROADMAP.md). Follow [ARCHITECTURE.md](../../ARCHITECTURE.md) for session scoping, preprint/published single-study counting, citation provenance, and qualitative evidence integrity.

| Boundary | Responsibility |
| --- | --- |
| Engine 2 / SQLite → comparison | Supply validated `PaperProfile` records, `Study`/`PaperVersion` links, source availability/coverage, and the target `CorpusSnapshot` (`corpus_id`). |
| Normalizer | Canonicalize equivalent terms across `problem`, `methods`, `datasets`, `metrics`, `findings`, and `limitations` while preserving every original extracted string. |
| Matrix & NetworkX builder | Assemble one row per unique `study_id`, construct typed nodes/edges backed by non-empty `evidence_ids`, and enforce strict non-inference from unknown cells. |
| Conflict & support aggregator | Compute distinct-study support counts (`len({study_id})`) per normalized label/combination and surface comparable conflicting findings for Engine 4. |
| Comparison → Engine 4 / 5 / Dashboard | Publish `ComparisonSnapshot` bound to `(session_id, job_id, corpus_id)` without overwriting earlier corpus snapshots. |

## Inputs and outputs

**Inputs.** `session_id`, `job_id`, `corpus_id` (`CorpusSnapshot`), all committed `PaperProfile`s (`Extraction` records across the six research fields) and `Study`/`PaperVersion` mappings belonging to `corpus_id`, optional curated alias table, and optional bounded `LabelNormalizer` model adapter.

**Outputs.** Persist and return a session-scoped `ComparisonSnapshot` containing:

- A `ComparisonMatrix` with exactly one `MatrixRow` per unique `study_id` in `corpus_id`, retaining linked `version_id`s, source availability, and per-dimension `MatrixCell` records with `status`, verbatim `original_values`, `normalized_labels`, cited `version_id`, and `evidence_ids`.
- A typed `EvidenceGraph` (NetworkX `MultiDiGraph` + serializable `GraphNode`/`GraphEdge` tables) where every factual edge records `study_id`, `version_id`, `corpus_id`, `polarity` (`supported` or `explicit_negative`), and non-empty `evidence_ids` resolving to stored `Passage`s.
- Distinct-study support counts per normalized method, dataset, metric, problem, and `(problem, method, dataset)` combination (`count(unique study_id)`), plus `ConflictPair` records identifying comparable studies with opposing outcomes and both sides' `evidence_ids`.
- Explicit summary counts of `unreported`, `insufficient_evidence`, and unanalyzed (`metadata_only` / `failed`) cells, plus normalization provenance (`deterministic`, `alias_table`, or `model_proposed`) and any model usage.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| RC-01 | Enforce `session_id` and `corpus_id` scoping on all reads and writes. Count each unique `study_id` at most once in matrix rows and aggregate support counters. When both a preprint and published version of the same `study_id` were analyzed, fold them into one `MatrixRow` (preferring peer-reviewed/published metadata for row display) while retaining each cell and edge's exact cited `version_id` and distinct passage citations. |
| RC-02 | Normalize equivalent labels across studies (case, whitespace, punctuation, deterministic alias dictionary, and optional bounded LLM alias clustering) while preserving every verbatim `original_value`. Record the normalization method (`deterministic`, `alias_table`, `model_proposed`) and never silently merge genuinely distinct concepts (e.g., `"ResNet-50"` vs `"ResNet-101"`). |
| RC-03 | Build the NetworkX graph strictly from validated extraction records—never from unverified raw text. Every factual edge (`ADDRESSES`, `USES_METHOD`, `EVALUATED_ON`, `MEASURES`, `REPORTS_FINDING`, `REPORTS_LIMITATION`) must carry `study_id`, `version_id`, `corpus_id`, `polarity`, and non-empty `evidence_ids`. Reject and log any attempt to create a factual edge without valid `evidence_ids`. |
| RC-04 | Preserve `unreported`, `insufficient_evidence`, and `unavailable` cells explicitly in the matrix. Never convert an unknown or empty cell into an `explicit_negative` value, a negative graph edge, or evidence of absence. |
| RC-05 | Detect comparable conflicting findings (`ConflictPair`): identify studies sharing comparable normalized context (same normalized problem/dataset/metric or benchmark/platform) whose validated findings or polarity conflict (`supported` vs `explicit_negative`, or contradictory qualitative/quantitative outcomes), preserving both studies' `version_id`s and `evidence_ids`. |
| RC-06 | Bind every `ComparisonSnapshot` to an immutable `corpus_id`. When Engine 5 ingests new studies and advances `corpus_id`, recompute the updated matrix, graph, support counts, and conflicts cleanly for the new `corpus_id` without mutating or deleting snapshots recorded for earlier `corpus_id`s. |
| RC-07 | Persist matrix rows, normalized aliases, graph edges, and conflict records atomically in SQLite keyed by `(job_id, corpus_id)`. Re-running comparison on an already-committed `(job_id, corpus_id)` must return identical outputs with zero duplicate edges, counts, or model charges. |

## Acceptance criteria

Exercise these cases offline with validated `PaperProfile` fixtures (including `edge-latency-v1`-equivalent profiles), a fake normalizer model, and a temporary SQLite database.

| Case | Observable result |
| --- | --- |
| Preprint/published deduplication (`RC-01`) | A corpus containing analyzed preprint `benchmark-v1` and published `benchmark-v2` under `study_id="benchmark"` produces `1` `MatrixRow`, contributes `1` to support counts for shared methods/findings, and retains exact cited `version_id`s on every cell and edge. |
| Alias normalization (`RC-02`) | `"Raspberry Pi 4B"` and `"Raspberry Pi 4"` normalize to one shared label for graph grouping and support counts while both original strings remain intact on their respective matrix cells; `"ResNet-50"` and `"ResNet-101"` remain distinct. |
| Evidence-backed graph & unknown guard (`RC-03`, `RC-04`) | Attempting to insert a factual graph edge with `evidence_ids=()` or from an `unreported`/`insufficient_evidence` extraction fails validation. Matrix cells for `Sample size` (`unreported`) and `metadata_only` studies render as explicit unknown/unavailable and create zero factual graph edges. |
| Comparable conflict detection (`RC-05`) | Feeding `starting-v1` vs `expanded-v2` from `edge-latency-v1` surfaces the conflict between `benchmark` (`explicit_negative` on Raspberry Pi 4 latency) and `counterexample` (`supported` median latency on Raspberry Pi 4) with both `evidence_ids`. |
| Corpus evolution & replay (`RC-06`, `RC-07`) | Building `starting-v1` and then rebuilding on `expanded-v2` updates counts and conflicts on `expanded-v2` while preserving `starting-v1` intact; replaying `starting-v1` executes zero new normalizer calls and writes zero duplicate edges. |

## Proposed defaults

1. **Normalization precedence.** Apply deterministic string canonicalization and curated alias mapping first; treat optional LLM label clustering as additive, auditable, and disabled by default in fixed-baseline experiments unless matched across systems.
2. **Preprint folding priority.** When both a preprint and published version of one `study_id` are analyzed, prefer the peer-reviewed published version's field extraction on direct duplicates while keeping non-overlapping passage citations from both versions inspectable.

### Engine 3 gap evidence boundary

- For every gap, call `PaperHandoff.validate_gap` on each contributing paper with the exact fields used and the proposed assertion kind. Honor a rejection or a tentative result when publishing the comparison evidence for the gap.
- Show each contributing claim with its verbatim supporting quote and physical page number. Use the explicit abstract location for abstract citations and preserve the cited paper version. Include all spans needed for a multi-span claim.
- A gap resting on a single claim is tentative. Abstract-only observations can support a tentative lead. A study-scoped absence requires an explicit negative that passes the handoff validator. A universal absence assertion fails validation.
- Mark a gap established only when it has `fully_supported` claims from at least two distinct papers and passes the handoff checks. Count preprint and published versions of the same study once.
- `Verified` means model-verified. The previous seven-output audit found two partial claims accepted as fully supported. That small sample documents residual false-accept risk and cannot estimate the general error rate.

# Engine 3 — Final implementation plan

**Status:** Final plan, ready for implementation. No code has been written yet.
**Prepared:** 2026-12-11 on `feature/engine-3` (base commit `522cde8`).
**Inputs:** [spec.md](spec.md), [plan.md](plan.md), [tasks.md](tasks.md), [readiness-report.md](readiness-report.md), the Phase 1.5 decision proposal, and the current Engine 2 code.

This plan has three goals: **accurate comparison results**, **visible uncertainty**, and **measurable correctness**. Wherever a choice traded coverage against accuracy, this plan picks the option that cannot produce a false fact. Unknowns stay unknown, distinct concepts stay distinct, and every factual output traces to a verified, resolvable passage.

---

## 1. Decision record

The Engine 3 owner delegated these decisions on 2026-12-11. The first implementation step (RC-T00) applies them to the canonical documents.

| ID | Decision | Outcome |
|---|---|---|
| **A** | Engine 2 adapter | **Approved.** A read-only `load_comparison_input()` reuses Engine 2's public readers, runs under `worker_slot`, and resolves both citation namespaces. Tests must prove it writes nothing. |
| **B** | Verified-claim gate | **Approved.** Claims are sorted into three tiers: `verified`, `unverified` and `audit_only`. Only `verified` claims produce factual cells, edges, counts or conflict sides. |
| **C** | Normalization | **Approved.** Canonicalization works on tokens and keeps every digit. The alias table v1 is scoped by dimension and has a numeric guard. Entity labels must appear literally in verified clause spans. **The LLM normalizer stays disabled.** Only its interface and validation boundary are built. |
| **D** | Snapshot identity | **Approved (Option 2).** `snapshot_id = stable_key(session_id, job_id, corpus_id, input_digest, config_digest)`. Identical inputs return the stored snapshot. Changed inputs or configuration create a new snapshot. Snapshots are never mutated. This amends the wording of RC-07. |
| **E** | Fixtures and conflicts | **Approved.** A new frozen dataset, `edge-latency-comparison-v1`, labels every record's origin. "Did not report latency" is a study-scoped explicit negative about *reporting*. The edge-latency pair is a `coverage_contrast` with `contradiction_asserted=False`. Detection of quantitative contradictions is deferred. |
| **F** | Gap checks across versions | **Approved (conservative default).** Only the scored version's `PaperHandoff.validate_gap` counts as handoff validation. Acquired-version evidence is `not_handoff_validated`: it is shown and can support a tentative lead, but it can never establish a gap. Engine 3 does **not** call `validate_gap_evidence` directly in v1. |

**Amendments made when the evaluation datasets were frozen (2026-12-11)** — rules R1–R15, see [dataset-review.md](dataset-review.md):
- **C:** entity labels come only from qualifiers, never from claim subjects (R1). `canonical_key` keeps minus signs, exponents and comparison symbols (R4).
- **F:** a request on a non-scored version is first checked by Engine 3 and can be `rejected` (R15). A field with a handoff discrepancy is `rejected` even for the scored version (R14). Engine 3 still never calls `validate_gap_evidence` directly.
- **B:** a challenged negative is never a cell's primary claim, and it gives no entity edge, count or conflict side (R2).

**Record these sign-offs in `verification.md` before merge.** AGENTS.md requires them for shared files and other teams' interfaces. They don't block starting implementation.

- The Engine 2 owner accepts the tables and payloads listed in §5.2 as a read interface.
- The team approves adding `networkx` to `pyproject.toml`.
- The Engine 4 and 5 owners agree to reference `snapshot_id` and to consume `ConflictPair.kind` and `GapCheck.strength`.

## 2. Scope

**In scope:**
- read saved Engine 2 records for one corpus;
- classify claims;
- normalize labels;
- build the study matrix, the NetworkX evidence graph, distinct-study support counts and conflict pairs;
- route gap checks;
- persist immutable snapshots and replay them;
- provide a CLI;
- build an offline evaluation harness and frozen evaluation datasets.

**Out of scope for v1:**
- a live LLM normalizer;
- detecting quantitative contradictions;
- broader/narrower alias relations (for example "median inference latency" ⊂ "latency");
- any change to Engine 2 or to shared contracts;
- FastAPI routes and dashboard views;
- Engine 4 gap generation.

## 3. Accuracy principles (binding on every task)

1. **Fail closed.** If a claim, citation or label cannot be proven, it drops to a weaker tier. Nothing is ever promoted.
2. **No new facts.** Engine 3 never extracts claims or entities from free text. Labels come only from verified, source-anchored clause spans.
3. **Under-merging beats over-merging.** Treating two equivalent labels as different only costs recall. Merging two distinct labels is a defect.
4. **Unknown is never negative.** `unreported`, `insufficient_evidence` and `unavailable` never produce an edge, a count, a conflict side or an absence claim.
5. **Version-exact provenance.** Every cell, edge and conflict keeps the exact `version_id`, document, page or abstract location, offsets and verbatim quote of its evidence.
6. **Determinism.** The same inputs and configuration give a byte-identical snapshot payload in any process.
7. **Expected outputs are written first.** Hand-author and review the expected results in the evaluation datasets, and freeze them **before** writing the code that produces them. Never regenerate expected outputs from engine output. Any change needs a new dataset ID.
8. **A pre-commit invariant validator** (§9.1) runs on every snapshot before it is committed. Any violation aborts the commit.

## 4. Module layout

```text
pyproject.toml                                  + "networkx>=3.2,<4" in [project].dependencies (RC-T04)
src/research_gap/comparison/
  __init__.py
  __main__.py                                   CLI: list-corpora | build | show
  contracts.py                                  §6 contracts
  engine2_adapter.py                            §5 read-only adapter + input_digest
  claim_gate.py                                 §7.1 tier classification
  aliases.py                                    ALIAS_TABLE_V1 + digest + load-time guard
  normalizer.py                                 canonical_key, alias mapping, anchored labels, LabelNormalizer protocol
  matrix.py                                     version folding, status mapping, unknown summary
  graph.py                                      nodes/edges, NetworkX MultiDiGraph, support counts, query helpers
  conflicts.py                                  comparable context + conflict kinds
  gaps.py                                       GapCheck routing + distinct-study gap aggregation
  invariants.py                                 pre-commit validator (§9.1)
  repository.py                                 SQLite schema, commit, replay, reads
  engine.py                                     ComparisonEngine orchestration
src/research_gap/comparison_evaluation.py       offline accuracy harness (CLI)
tests/comparison/
  __init__.py
  seed.py                                       builds Engine 2-shaped SQLite fixtures through Engine 2 write paths
  test_contracts.py  test_repository.py  test_engine2_adapter.py  test_claim_gate.py
  test_normalizer.py test_matrix.py      test_graph.py            test_conflicts.py
  test_gaps.py       test_comparison.py  test_evaluation.py
evaluation/datasets/
  edge-latency-comparison-v1.json               derived frozen fixture + expected outputs
  engine3-normalization-labels-v1.json          labeled same/different label pairs
  engine3-scenarios-v1.json                     labeled synthetic scenarios + expected outputs
evaluation/results/engine3-*.json               harness outputs
```

Engine 3 code lives in `src/research_gap/comparison/`, never in `backend/` (AGENTS.md).

## 5. Engine 2 adapter (Decision A)

### 5.1 Interface

```python
ADAPTER_REVISION = "engine2-adapter-v1"

def load_comparison_input(repo: AcquisitionRepository, *, corpus_id: str,
                          index_config_key: str) -> ComparisonInput:
    """Read saved Engine 2 records for one corpus snapshot.
    Never dispatches and never writes rows. The caller holds worker_slot(repo.jobs.path)."""
```

`index_config_key` comes from the checked-in retrieval lock: `ChunkConfig.model_validate(lock["chunk_config"]).key`, which is what `field_profiles.py:268-270` uses. Use the lock file `evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json`.

### 5.2 What it reads (SELECT only)

| Data | Source |
|---|---|
| Corpus membership | `corpus_snapshots` for `(session, job, corpus_id)`. An unknown corpus raises `ValueError`. |
| Study metadata | `repo.jobs.view(repo.ids).discovery`, which must be a completed job: `RankedStudy.versions`, `scored_version_id`, `ambiguous_matches` |
| Acquired sources | `source_documents` rows with `document_id ∈ corpus`. Raises if any corpus document has no row. |
| Strategy C profiles | `engine2_strategy_profiles WHERE strategy='C' AND document_id IN corpus`, decoded with `StrategyStore.decode_profile` (static) |
| On-demand results | `engine2_strategy_plans WHERE strategy='on_demand' AND operation LIKE 'evidence-%:result' AND document_id IN corpus`, decoded with `EvidenceResult.model_validate` |
| Cited stored records | `engine2_strategy_slices` (strategy `'C'`), then `passages` (`config_key = index_config_key`) |
| Index status | `document_indexes` for `index_config_key` |
| Screening | `load_preliminary_profiles(repo)` |
| Handoff | `load_paper_handoff(repo, index_config_key=…)` |

**Never call:**
- the `StrategyStore`, `StrategyAnalyst` or `PassageIndex` constructors (the `StrategyStore` constructor writes; see `strategy_store.py:57-65`);
- `AcquisitionRepository.summary()` (it writes to `corpus_snapshots`);
- any `run_*` function, `prepare_full_text` or `investigate_paper`.

### 5.3 Identity, membership and citation rules

- **Study key:** always `RankedStudy.id`; never re-derive it from a title or DOI. Pass `ambiguous_matches` through unchanged and show the pair as separate rows.
- **Profile identity:** use a profile only if `(session_id, job_id, document_id, study_id, version_id)` equals the source's scope, document, study and `acquired_version_id`. Otherwise the profile is `audit_only` with reason `profile_identity_mismatch`. `profile.corpus_id` must exist in `corpus_snapshots` for the same scope. Keep it as `analysis_corpus_id`. Select by document membership, **not** by `profile.corpus_id == corpus_id`.
- **Versions:** each study has a `VersionInput` for the scored version (record metadata, screening, `PaperHandoff`) and for the acquired version (`AcquisitionOutcome`, strategy C profile, on-demand results). When the two are the same version, there is one `VersionInput` with both roles.
- **Strategy C citations:** look up the stored record by ID in slices first, then in passages. Require `resolve_hit(outcome, RetrievedPassage(passage=p, version_id=outcome.acquired_version_id, rank=1, score=0), stored)`. This mirrors `StrategyAnalyst.citation` (`strategy_engine.py:531-539`).
- **On-demand citations:** look up in passages only. The result must have `index_config_key == pinned`, and `study_id`/`version_id` must equal the acquired source. This mirrors `_verified_requests` (`field_profiles.py:180-202`).
- **Abstract screening spans:** use `resolve_abstract_span(repo, study_id, span)` and the derived ID `stable_key("abstract-span", study_id, version_id, abstract_sha256, start, end)`. These are never factual.
- **Missing metadata:** if a corpus study is not in `discovery.selected`, take kind and peer review from `AcquisitionOutcome.paper_version`, set `title=None`, and add the diagnostic `title_unavailable`.
- **One integrity code per citation (RC-T01b):** `scope_mismatch` when the citation's study or document differs from the source; else `citation_missing_record` when no stored record exists (kind `missing_record`); else `citation_unresolved` when `resolve_hit` fails. A claim's `tier_reasons` collect every citation's code.
- **Diagnostics (sorted):** `shortlisted_outside_corpus:<study>`, `title_unavailable:<study>`, `profile_identity_mismatch:<study>`, `index_status_identity_mismatch:<study>`, `abstract_span_unresolved:<study>:<field>` (the observation is dropped).
- **Handoff discrepancies (R11)** are computed per study by `claim_gate.handoff_discrepancies`, which re-applies Engine 2's filter to the gated claims. Each records every gate reason code, sorted.

### 5.4 Input digest

`input_digest = stable_key(ADAPTER_REVISION, index_config_key, corpus_id, *sorted_document_ids, *per_document_parts, screening_sha, discovery_sha, handoff_sha)`.

- Each document part is `sha256` of: the stored `source_documents.outcome` string, the strategy C profile payload (or `"absent"`), the sorted on-demand payload hashes, the `document_indexes` payload, and the sorted hashes of the stored citation records.
- `discovery_sha` hashes the canonical JSON of the selected studies in the corpus.
- `handoff_sha` hashes the canonical JSON of the handoff.
- Canonical JSON means `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`. Every collection is sorted before hashing.

## 6. Contracts (`comparison/contracts.py`)

Every contract subclasses `research_gap.contracts.Contract` (frozen, `extra="forbid"`). Collections are tuples in a deterministic order.

| Contract | Fields | Validators |
|---|---|---|
| `CitedSpan` | `evidence_id`, `kind: analysis_slice\|index_passage\|abstract_span\|missing_record`, `study_id`, `version_id`, `document_id`, `page: int\|None`, `start`, `end`, `quote`, `representation_id`, `region_id`, `resolved: bool` | if resolved: `start < end` and `len(quote) == end - start`; `missing_record` (no stored record in either namespace, so its kind is unknown) is never resolved |
| `ClaimRecord` | `claim_id`, `origin: strategy_C\|on_demand`, `study_id`, `version_id`, `document_id`, `field: ResearchField`, `value` (verbatim), `subject`, `attribute`, `qualifiers: tuple[Qualifier, ...]`, `polarity: supported\|explicit_negative\|None`, `verdict`, `clause_support: tuple[ClauseSupport, ...]`, `citations: tuple[CitedSpan, ...]`, `possible_conflicts`, `analysis_corpus_id`, `tier: verified\|unverified\|audit_only`, `tier_reasons: tuple[str, ...]` | `tier="verified"` requires every gate check in §7.1, all citations `resolved`, and a non-`None` polarity for `strategy_C` |
| `ScreeningObservation` | `study_id`, `version_id`, `field`, `value`, `span: CitedSpan` | `span.kind == "abstract_span"` |
| `VersionInput` | `version_id`, `roles`, `kind: preprint\|published\|unknown`, `peer_reviewed`, `title`, `document_id`, `availability`, `parsing`, `source_reason`, `index_status`, `profile_status`, `evidence_source`, `field_states` and `extractions` (strategy C profile), `screening_status` and `screening_states` (abstract screening), `handoff: PaperHandoff\|None` | `handoff`, `screening_*` only when `"scored" in roles`; profile fields only when `"acquired" in roles` and the profile identity is valid |
| `StudyInput` | `study_id`, `versions`, `ambiguous_with`, `claims`, `observations` | unique `version_id`; at most one `scored` version, while several `acquired` versions are allowed for synthetic fixtures (R12) |
| `ComparisonInput` | `session_id`, `job_id`, `corpus_id`, `document_ids`, `index_config_key`, `studies`, `input_digest`, `diagnostics` | unique `study_id` |
| `NormalizedLabel` | `label_id`, `raw`, `canonical`, `dimension: method\|dataset\|metric\|condition`, `rule: deterministic\|alias_table\|model_proposed`, `alias_entry_id`, `anchor_claim_id`, `anchor_evidence_id` | `raw` and `canonical` are non-empty |
| `CellClaim` | `claim_id`, `version_id`, `polarity`, `value`, `evidence_ids`, `primary: bool`, `duplicate_of`, `challenged` | at least one evidence ID; only a non-primary explicit negative can be `challenged`; a cell is `challenged` exactly when one of its claims is |
| `MatrixCell` | `study_id`, `field`, `status: supported\|explicit_negative\|unreported\|insufficient_evidence\|unavailable`, `version_id` (cited or primary), `original_values`, `normalized_labels`, `evidence_ids`, `examined_passage_ids`, `claims: tuple[CellClaim, ...]`, `audit_claim_ids`, `observations`, `field_state`, `evidence_level`, `reason`, `challenged`, `cross_version_tension`, `version_states` | A factual status needs ≥1 verified claim and non-empty `evidence_ids`. Unknown statuses need `claims=()`, `evidence_ids=()` and `original_values=()`. |
| `MatrixRow` | `study_id`, `display_version_id`, `title`, `version_ids: tuple[(version_id, roles)]`, `ambiguous_with` (RC-T03), `availability`, `cells: dict[ResearchField, MatrixCell]` | all six fields present; `ambiguous_with` sorted, unique, and not the row's own study |
| `ComparisonMatrix` | `rows` | `study_id` unique across rows |
| `GraphNode` | `node_id`, `kind: study\|claim\|method\|dataset\|metric`, `canonical`, `raw_labels` | |
| `GraphEdge` | `edge_id`, `source_id`, `target_id`, `relation`, `study_id`, `version_id`, `corpus_id`, `claim_id`, `polarity: supported\|explicit_negative`, `evidence_ids: tuple[str, ...]` (`min_length=1`) | non-empty evidence (RC-03) |
| `ConflictPair` | `conflict_id`, `kind: coverage_contrast\|finding_polarity_opposition`, `dimension`, `normalized_context`, `study_a`, `study_b`, `version_a`, `version_b`, `claim_a`, `claim_b`, `evidence_a`, `evidence_b`, `reason`, `contradiction_asserted: Literal[False]`, `requires_review`, `context_complete` | `study_a != study_b`; both evidence sets non-empty |
| `GapCheck` | `study_id`, `version_id`, `fields`, `kind`, `strength: verified_basis\|tentative\|rejected\|not_handoff_validated`, `validator: paper_handoff\|None`, `reason` | `validator="paper_handoff"` only for a scored version; `not_handoff_validated` requires `validator=None`; `rejected` and `not_handoff_validated` need a reason (R15) |
| `SupportCount` | `dimension: method\|dataset\|metric\|problem\|combination`, `key`, `supported_studies: tuple[str, ...]`, `explicit_negative_studies: tuple[str, ...]` | sorted and unique |
| `UnknownSummary` | `unreported`, `insufficient_evidence`, `unavailable`, `metadata_only_studies`, `failed_studies`, `not_handoff_validated_versions` | |
| `ComparisonSnapshot` | `snapshot_id`, `sequence`, `session_id`, `job_id`, `corpus_id`, `input_digest`, `config_digest`, `index_config_key`, `matrix`, `nodes`, `edges`, `support_counts`, `conflicts`, `unknown_summary`, `normalizer_identity`, `usage: {model_calls, tokens}`, `diagnostics`, `handoff_discrepancies`, `handoffs` (Engine 2's `PaperHandoff` per scored version) | `usage.model_calls == 0` in v1; `diagnostics` and `handoffs` sorted and unique |

## 7. Processing rules

### 7.1 Claim gate (`claim_gate.py`, Decision B)

**`verified`** requires **all** of the following:

| Check | `strategy_C` `CheckedClaim` | `on_demand` `EvidenceResult` |
|---|---|---|
| Verdict | `verdict == "fully_supported"` | `status == "verified"` and `verdict == "fully_supported"` |
| Clause evidence | `clause_support` non-empty | `clause_support` non-empty |
| Citations | non-empty, and every one resolves (§5.3) | non-empty, and every one resolves |
| Tension | `possible_conflicts == ()` | — |
| Scope | profile identity valid; the citations' `study_id`/`document_id` equal the source | `index_config_key` pinned; version equals the acquired version |

**`unverified`** (kept for audit; never factual):
- `partially_supported`, `insufficient`, `contradicted`, `unavailable`;
- the older `supported` verdict;
- `fully_supported` with empty `clause_support`;
- any claim with `possible_conflicts`;
- on-demand `evidence_found_unverified` or `unresolved`.

Keep Engine 2's reasons (`uncovered_parts`, `observations`, `reason`).

**`audit_only`** (integrity failures):
- a citation that cannot be resolved or has been tampered with;
- a study, document or version mismatch;
- the wrong `index_config_key`;
- a profile identity mismatch.

Abstract `ScreeningObservation`s are listed separately as observations.

**Tier reasons (R7):** `tier_reasons` lists every failed check, sorted, using these codes:
- `legacy_supported_verdict`, `verdict_<verdict>` (`verdict_missing` when there is none), `missing_clause_support`, `missing_citations`, `possible_conflicts`, `on_demand_<status>`;
- integrity codes: `citation_unresolved`, `citation_missing_record`, `scope_mismatch`, `wrong_index_config`, `profile_identity_mismatch`.

A claim with any integrity code is `audit_only`; otherwise any code makes it `unverified`. On-demand citations are resolved against records stored under the pinned key.

**Polarity:** `ProposedClaim.polarity` maps `positive` → `supported` and `explicit_negative` → `explicit_negative`. On-demand claims have `polarity=None` and produce claim-node edges only (§7.4).

**Handoff discrepancy:** if the handoff counts a claim as verified (`field_profiles.py:138-141`) but the gate does not, record `handoff_discrepancies[(study_id, version_id, field)]` with the gate's reason. Never follow either side silently.

**Challenged negative (R2):** an `explicit_negative` claim is challenged when a verified on-demand claim in the same field and version differs from it. This mirrors `field_profiles.py:160-162`. A challenged negative:
- is never the cell's primary claim, so the challenging claim becomes primary, the cell is `supported`, and the cell has `challenged=True`;
- stays in the cell as a non-primary claim with its claim edge;
- gives no entity edge, no support count and no conflict side;
- is never eligible for `scoped_absence`.

### 7.2 Normalization (`normalizer.py`, `aliases.py`, Decision C)

**`canonical_key(raw)`:**
1. Apply NFKC and casefold.
2. Map the dash variants `‐ ‑ ‒ – — −` to `-`.
3. Strip surrounding quotes, brackets and trailing `.,;:`.
4. Split into tokens (R4; the exact definition and its test pairs are in `engine3-normalization-labels-v1`):
   - **Numbers:** `\d+(\.\d+)*` or a leading decimal `\.\d+`, kept as written, with an optional exponent `e[+-]?\d+`. A minus sign belongs to the number when the `-` comes directly before it and is at the start or follows a character that is neither a letter nor a digit. So `−20`, `SNR -5` and `1e-5` keep their sign; `ResNet-50` and `10-20` do not.
   - **Words:** runs of letters. Letters and digits are always split apart, except inside an exponent.
   - **Symbols:** `% + # < > ≤ ≥ ≈ ~ ±` are always tokens; `/` and `×` are tokens only between two digits. Every other character separates tokens.
5. Join the tokens with single spaces.

The numeric guard compares the multisets of number tokens, including sign and exponent.

**Amended in RC-T02 (stricter than the frozen definition; no dataset expectation changes):** before NFKC, superscript and subscript characters are surrounded by separators. NFKC alone would turn `10³` into `103` and merge the two; with the separators `10³` becomes `10 3`, and every digit is still kept.

Results: `ResNet-50`, `ResNet 50` and `resnet50` all become `resnet 50`; `ResNet-101` becomes `resnet 101`. Never:
- stem words;
- drop digits, units, version or size tokens;
- use fuzzy, edit-distance, phonetic or embedding matching.

**`ALIAS_TABLE_V1`** is a tuple of entries `{entry_id, dimension, canonical, aliases, rationale}`. Its digest is `ALIAS_TABLE_DIGEST`, part of `config_digest`. The loader rejects:
- an alias claimed by two canonicals in one dimension;
- an empty canonical;
- **the numeric guard:** any alias whose multiset of digit tokens differs from the canonical's. **Amended in RC-T02:** v1 has no `numeric_override`. An alias that changes a number is always rejected; adding an override needs a plan amendment and a dedicated test for that exact pair.

The loader also rejects (RC-T02): a duplicate `entry_id`; an unknown dimension; an entry with no aliases; a canonical or alias that is not already its own canonical key (it could never match); an alias equal to its canonical; and an alias chain, where an alias of one entry is the canonical of another in the same dimension. A lookup answers only for aliases, so a canonical maps to itself with rule `deterministic`.

The initial entries cover the RC-02 acceptance pair (`Raspberry Pi 4B` → `Raspberry Pi 4`, dimension `condition`). Further entries are added only with a rationale and a labeled pair in `engine3-normalization-labels-v1`. A test checks both for every alias, and pins `ALIAS_TABLE_DIGEST`, so any table change is deliberate.

**Anchored entity labels:** a candidate label becomes a `NormalizedLabel` only if all of these hold:
- it is a qualifier named `method`, `dataset`, `metric` or `condition`;
- the claim is `verified`;
- `normalize_quote(label)` (`claim_support.py:29`) is a substring of `normalize_quote` of a span quote in the claim's `clause_support` clause equal to the qualifier text.

**Amended in RC-T02 (stricter):**
- The span's `passage_id` must be one of the claim's resolved citations, and the span quote must lie inside that citation's stored text.
- The occurrence must be a whole phrase. It may not touch a letter or digit, or a joiner (`- . , / × : @ _ + '` and dash variants) that continues into one. A label starting with a number may not follow a sign or decimal point, and a label ending in a digit may not be followed by `%`, `‰` or `°`.
- Without these rules, `mAP@0.5` would anchor inside `mAP@0.5:0.95`, `Raspberry Pi 4` inside `Raspberry Pi 400`, `20 °C` inside `-20 °C`, and `BERT` inside `BERT-base`.
- The cost is a recall miss for hyphenated suffixes: `ResNet-50-based` does not anchor `ResNet-50`.
- A rejected label is reported as `unanchored_label:<claim>:<dimension>:<reason>` (renamed in RC-T04 to match the frozen `sc22` expectation `unanchored_label:sc22-methods:method`; a `diagnostics_include` entry matches a diagnostic exactly or as a `:`-delimited prefix), with reason `empty_canonical`, `no_qualifier_clause` or `not_in_cited_span`.

**Amended (R1):** a claim's `subject` never becomes an entity. Subjects have no declared dimension; in the acceptance fixture they are "The benchmark" and "The study". The cost is that a method named only as a subject is missed, which is a recall miss (scenario `sc23`), never a false entity. Free-text values (`Extraction.value`, on-demand claims, findings, limitations and problem statements) are never parsed into entities.

**`LabelNormalizer` protocol:** `identity` and `propose(dimension, canonical_keys) -> tuple[AliasProposal, ...]`.
- The default is `DisabledNormalizer` (identity `"disabled"`, which never calls anything).
- Proposals go through the same guard. Rejected proposals are recorded with a reason and dropped. The RC-T02 reasons are:
  - `wrong_dimension` and `empty_or_identical`;
  - `not_canonical_form`;
  - `unknown_label`: a proposal may only relate keys it was given;
  - `numeric_guard` and `missing_rationale`;
  - `alias_already_mapped`, `alias_is_canonical` and `canonical_is_alias`, checked against the table and the proposals already accepted.
- `review_proposals` never calls `DisabledNormalizer`.
- A fake proposer exists for tests only.
- No live adapter is wired up, and `comparison_attempts` stays empty in v1.

### 7.3 Matrix (`matrix.py`)

**Rows:** one per `study_id` with at least one document in the corpus. Shortlisted studies outside the corpus go in diagnostics, not in rows.

**Display version:** the version with `peer_reviewed is True`; else one whose kind is published (same mapping as `acquisition/service.py:203-204`, pinned by a test); else the scored version.

**Cell status mapping:** take the first matching row.

| # | Condition | `status` | Recorded on the cell |
|---|---|---|---|
| 1 | Field has ≥1 `verified` claim | polarity of the primary claim (published before preprint, then Engine 2's chosen claim, then the lowest `claim_id`) | all verified claims as `CellClaim`s with their own `version_id`; `original_values` verbatim |
| 2 | Profile exists, `Extraction.status ∈ {supported, explicit_negative}`, but no claim passes the gate | `insufficient_evidence` | `reason="claim_not_fully_verified"`, `audit_claim_ids` |
| 3 | Profile `Extraction.status == "unreported"` (both `not_found_in_full_text` and the abstract-source `not_stated_in_abstract`) | `unreported` | `examined_passage_ids`, `field_state`, `evidence_level` |
| 4 | Profile label `rejected_by_verifier` | `insufficient_evidence` | `field_state`, `audit_claim_ids` |
| 5 | Profile label `source_limited` / `Extraction.status == "insufficient_evidence"` | `insufficient_evidence` | Engine 2's `reason` |
| 6 | No profile; screening `stated` | `insufficient_evidence` | `observations` (abstract, unverified) |
| 7 | No profile; screening `not_stated_in_abstract` | `insufficient_evidence` | `reason="not_captured_in_abstract_screening"` (no examined passage IDs) |
| 8 | No profile; screening `source_limited`, or screening not run but the source has text | `insufficient_evidence` | the reason |
| 9 | Version is `metadata_only`; or parsing failed with no abstract; or `PaperProfile.status == "unavailable"` with no verified claim; or no profile and no screening and no text | `unavailable` | `availability`, `parsing`, `source_reason` |

**Cell details (R5, R6):**
- Claims in a cell are ordered primary first, then by `(version_id, claim_id)`. A challenged negative is never primary.
- Every cell lists all non-verified claims for its study and field in `audit_claim_ids`. Screening observations attach to their field's cell whatever its status.
- Unknown cells have `version_id=None`. A row with more than one version gives each unknown cell `version_states`; a row with one version gives `{}`.
- `field_state` and `evidence_level` are recorded only by rows 3 and 4.
- Fixed reasons: `claim_not_fully_verified` (row 2), `screening_observation_unverified` (row 6), `not_captured_in_abstract_screening` (row 7), and `metadata_only` or `parsing_failed` (row 9). Any other row passes Engine 2's reason through.

**Folding versions:**
- Each version's claims keep their own `version_id`.
- Verified claims with the same `(field, polarity, canonical_key(value))` across versions are duplicates. The published or peer-reviewed one is `primary`; the other is kept with `duplicate_of` and its own citations.
- Opposite polarity across versions of one study sets `cross_version_tension=True`. That is **not** a `ConflictPair`.
- When no claim is verified, an unknown state from the acquired-version profile outranks screening. All per-version states are kept in `version_states`.

**Amended in RC-T03** (fills gaps in the rules above; no dataset expectation changed):
- **Choosing among unknown versions:** each version gets its own status from rows 2–9. The cell takes the state of the highest-ranked source: a profile (rows 2–5), then abstract screening (rows 6–8), then text nobody analyzed (row 8, reason `screening_not_run`), then no material (row 9). Ties go to the peer-reviewed version, then published, then scored, then the lowest `version_id`.
- **Primary order:** peer-reviewed, then published kind, then Engine 2's chosen claim (the profile field's value, strategy C only), then the lowest `claim_id`. The same key picks the representative of a duplicate group. Duplicates are grouped only among unchallenged verified claims, and a claim in the representative's own version is never marked `duplicate_of`.
- **R2 over version preference:** when a cell has a challenged negative, the primary is chosen among the verified on-demand results that challenge it, even if another version is published. Any disagreement across versions stays visible as `cross_version_tension`.
- **Tension:** two claims in different versions with different cell polarities. An on-demand result counts as `supported`.
- **Row 3 fails closed:** an `unreported` extraction with no examined passages becomes `insufficient_evidence` with reason `unreported_without_examined_passages`. The shared `Extraction` contract already rejects that state, so this is only a guard.
- **Row 9 reasons:** `metadata_only`, `parsing_failed`, `version_not_acquired` (a scored-only version without screening), then Engine 2's `source_reason`, then `profile_<status>` or `no_source_text`.
- **"Has text":** `abstract_only`, or `full_text` with parsing `parsed` or `partial`. A failed parse without a profile is treated as having no usable text.
- **Cells:** `field_state` holds Engine 2's whole `FieldEvidence`, so its reason is kept. `normalized_labels` are the anchored labels of the cell's claims. A label anchored to a non-verified claim raises an error.
- **Rows:** `MatrixRow.ambiguous_with` passes Engine 2's ambiguous matches through (required by `sc20`). `title` and `availability` come from the display version, falling back through the other versions in preference order. A study with no document in the corpus raises an error.
- **Unknown summary:** `metadata_only_studies` and `failed_studies` count studies whose every acquired version is metadata-only or failed to parse. `not_handoff_validated_versions` counts the distinct non-scored versions with at least one verified claim (R10).

### 7.4 Graph and support counts (`graph.py`)

**Nodes:**
- `study:{study_id}`
- `claim:{claim_id}`
- `{dimension}:{canonical}` for `method`, `dataset` and `metric`. `condition` labels are context only, not nodes.

**Edges (verified claims only):**
- *Claim edge:* `study → claim:{claim_id}`, one per verified claim. Its relation comes from the field: problem → `ADDRESSES`, methods → `USES_METHOD`, datasets → `EVALUATED_ON`, metrics → `MEASURES`, findings → `REPORTS_FINDING`, limitations → `REPORTS_LIMITATION`. Polarity is the claim's polarity, or `supported` for on-demand claims, because the node is the claim text itself.
- *Entity edge:* `study → {dimension}:{canonical}`, one per anchored label. Its relation comes from the dimension: method → `USES_METHOD`, dataset → `EVALUATED_ON`, metric → `MEASURES`.
  - A **positive** claim gives a `supported` entity edge.
  - An **explicit-negative** claim gives an `explicit_negative` entity edge **only** when the claim's field matches the dimension (methods/method, datasets/dataset, metrics/metric). Otherwise it gives no entity edge. This stops "did not improve accuracy on ImageNet" from being read as "not evaluated on ImageNet".
  - On-demand claims and challenged negatives (R2) never give entity edges.
- Every edge carries `study_id`, `version_id`, `corpus_id`, `claim_id`, `polarity` and `evidence_ids` (the claim's citation IDs).
- `edge_id = stable_key(snapshot key parts, relation, source_id, target_id, claim_id, *sorted(evidence_ids))`.
- Adding an edge with empty `evidence_ids`, or from a non-verified claim, raises. The builder logs it as a diagnostic and keeps sibling edges.

**NetworkX:** an `nx.MultiDiGraph` built from the node and edge tables, with `key=edge_id`. Query helpers:
- `studies_with(dimension, canonical, polarity="supported")`
- `neighbors_of(node_id)`
- `co_occurrence(dimension_a, dimension_b)` (counts distinct studies)
- `subgraph_for(study_ids)`

**Support counts:**
- For each `(dimension, canonical)`, `supported_studies` and `explicit_negative_studies` are sorted lists of distinct `study_id`s from entity edges.
- **R13:** a study with a `supported` edge for a key is not listed in that key's `explicit_negative_studies`, although both edges stay in the graph. A negative is scoped by its claim's context (for example "not on a Jetson Nano"), so it must not cancel positive evidence in a count. Consumers read the scope from the edge's claim.
- `problem` uses `canonical_key(value)` of verified `problem` claims.
- `combination` counts distinct studies with `supported` edges to a problem key, a method and a dataset.
- Counting is always `len(set(study_id))`.

**Amended in RC-T04** (gap-filling; no dataset expectation changed):
- `edge_id = stable_key(session_id, job_id, corpus_id, relation, source_id, target_id, claim_id, *sorted(evidence_ids))`. The snapshot ID also depends on `config_digest`, so the scope parts stand in for it. Edges are stored per snapshot anyway.
- `make_edge` is the only way to create an edge. It raises `EdgeRejected` (`claim_not_verified`, `no_evidence`, `unresolved_evidence` or `invalid_edge`). The builder logs `edge_rejected:<claim>:<target>:<reason>` and keeps sibling edges. The contracts already refuse such claims, so the gate is a second line of defence.
- Claim edges are made for every verified claim, including duplicates and challenged negatives. Entity edges come from every unchallenged strategy C claim, including duplicates. Two versions give two edges, and the counts take distinct studies.
- Nodes: one `study:` node per corpus study, with or without edges, plus each edge target. Entity nodes list the sorted raw labels that produced their edges; study and claim nodes have none.
- `problem` counts include only unchallenged strategy C claims, because on-demand results carry no polarity. A `combination` key is `"<problem>|<method>|<dataset>"`; canonical keys never contain `|`.
- Query helpers live on `EvidenceGraph`. `co_occurrence` counts distinct studies over supported edges, and `subgraph_for` returns a copy holding the studies, their edges and the nodes those edges reach.
- `label_claims(input, table)` returns the labels of all verified claims and one `unanchored_label:…` diagnostic per rejected qualifier.

### 7.5 Conflicts (`conflicts.py`, Decision E)

**Context of a verified claim:** the anchored canonical sets for metric, dataset and condition, plus method for method claims.

**`coverage_contrast`** is emitted when:
- claim N is `explicit_negative` in `methods`, `datasets`, `metrics` or `limitations`, from study A;
- claim P is `supported` from study B ≠ A;
- they share the N field's entity dimension (for `limitations`, any shared method, dataset or metric);
- if N has conditions, P shares at least one;
- if both name datasets, the sets intersect.

`context_complete` is true when both claims name a condition, and either both or neither name a dataset.

**`finding_polarity_opposition`** is emitted when both claims are in `findings` with opposite polarity, from different studies, sharing a metric and (if both state them) a dataset and condition. It sets `requires_review=True`.

**Pairing (R3):**
- Only claims without `duplicate_of` form pairs; a duplicate is represented by its primary.
- Side `a` is the explicit-negative claim.
- `normalized_context` is the sorted intersection of the two claims' anchored labels, written `{dimension}:{canonical}`.
- `dimension` is the negative field's entity dimension (`metric` for `findings`).

**Always:**
- `contradiction_asserted=False`.
- `conflict_id = stable_key(kind, *sorted((claim_a, claim_b)))`, deduplicated.
- `reason` is a fixed template that names the context and says the statements are not asserted to contradict each other.

**Never:** a pair within one study (that is `cross_version_tension`), a pair from unknown cells, or a quantitative comparison of magnitudes.

**Amended in RC-T05** (gap-filling; no dataset expectation changed):
- **Sides:** only verified strategy C claims with a polarity, not challenged (R2) and without `duplicate_of`, can be a side. On-demand results carry no polarity, so they are never a side. The detector checks eligibility itself and ignores labels of ineligible claims.
- **Positive side:** the supported claim P may come from any field; it only has to share the context.
- **`normalized_context`:** the sorted intersection of the two claims' full anchored label sets, in all four dimensions.
- **`limitations`:** `dimension` is the first shared entity dimension, in the order method, dataset, metric. Shared conditions alone are not enough.
- **`finding_polarity_opposition`:** `context_complete` uses the same rule as `coverage_contrast`.
- **Ambiguous matches:** a pair between two studies Engine 1 marked as an ambiguous match is still emitted, with `requires_review=True` and a reason saying they may be the same work. Engine 3 never merges them, but it must not present them as independent studies without review.
- **`reason` templates:** `coverage_contrast`: "Study A states it did not cover [context]; study B reports it." `finding_polarity_opposition`: "Studies A and B report findings of opposite polarity on [context]; comparability needs review." Both end with "The statements are not asserted to contradict each other."

### 7.6 Gap routing (`gaps.py`, Decision F)

`gap_check(snapshot, study_id, version_id, fields, kind) -> GapCheck`:
- **Scored version:**
  - **R14:** if a requested field has a handoff discrepancy (§7.1), return `strength="rejected"`, `validator="paper_handoff"`, `reason="handoff_discrepancy:<first such field>"`. Engine 2's filter does not re-resolve citations, so on its own it would return `verified_basis` for a field resting on a tampered or missing citation (scenario `sc07`).
  - Otherwise return the result of `PaperHandoff.validate_gap(fields, kind=kind)` with `validator="paper_handoff"`. A raised `ValueError` maps to `strength="rejected"` with its message.
- **Any other version (R15)**, with `validator=None`. Engine 3 runs its own checks first, in this order:
  1. `universal_absence` → `rejected`, reason `"paper fields cannot establish universal absence"`.
  2. A field with no verified claim in this version → `rejected`, reason `no_verified_claim_in_version:<field>`.
  3. `scoped_absence` with no unchallenged, verified explicit negative in this version for any requested field → `rejected`, reason `no_unchallenged_verified_explicit_negative:<fields joined by ",">`.
  4. Otherwise → `not_handoff_validated`, reason `acquired_version_has_no_paper_handoff` (or `scored_version_has_no_paper_handoff` when the scored version has no handoff in the snapshot).

  Without these checks, a request on an acquired version could never be rejected, even for universal absence.

`aggregate_gap_support(checks) -> tentative|established|insufficient` (R9):
- `established` requires ≥2 **distinct** `study_id`s with `verified_basis`, and no contributor that is `rejected`, `tentative` or `not_handoff_validated`.
- `insufficient` applies when there is no contributor that is not `rejected`.
- Everything else is `tentative`.
- Two versions of one study count as one study.

### 7.7 Snapshot identity, persistence and replay (`repository.py`, Decision D)

`config_digest = stable_key(COMPARISON_REVISION, GATE_REVISION, NORMALIZER_REVISION, MATRIX_REVISION, GRAPH_REVISION, CONFLICT_REVISION, ALIAS_TABLE_DIGEST, normalizer.identity)` (amended in RC-T06: every rule revision is included, so a change to any builder gives a new snapshot).

**Schema:** additive, `CREATE TABLE IF NOT EXISTS`, created after `AcquisitionRepository` has ensured `corpus_snapshots` exists.

```sql
CREATE TABLE IF NOT EXISTS comparison_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL, job_id TEXT NOT NULL, corpus_id TEXT NOT NULL,
    input_digest TEXT NOT NULL, config_digest TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    payload TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE (session_id, job_id, corpus_id, input_digest, config_digest),
    UNIQUE (session_id, job_id, corpus_id, sequence),
    FOREIGN KEY (session_id, job_id, corpus_id) REFERENCES corpus_snapshots(session_id, job_id, corpus_id)
);
CREATE TABLE IF NOT EXISTS comparison_rows (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    study_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, study_id)
);
CREATE TABLE IF NOT EXISTS comparison_edges (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    edge_id TEXT NOT NULL, relation TEXT NOT NULL,
    source_id TEXT NOT NULL, target_id TEXT NOT NULL,
    study_id TEXT NOT NULL, version_id TEXT NOT NULL, claim_id TEXT NOT NULL,
    polarity TEXT NOT NULL CHECK (polarity IN ('supported', 'explicit_negative')),
    evidence_ids TEXT NOT NULL CHECK (json_array_length(evidence_ids) > 0),
    PRIMARY KEY (snapshot_id, edge_id)
);
CREATE TABLE IF NOT EXISTS comparison_aliases (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    label_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, label_id)
);
CREATE TABLE IF NOT EXISTS comparison_conflicts (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    conflict_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, conflict_id)
);
CREATE TABLE IF NOT EXISTS comparison_attempts (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL, job_id TEXT NOT NULL, snapshot_key TEXT NOT NULL,
    operation_id TEXT NOT NULL, input_reserved INTEGER NOT NULL, output_reserved INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'unresolved', 'settled', 'failed')),
    reply TEXT, elapsed REAL
);  -- reserved for a future approved normalizer; unused in v1
```

**Build flow (`ComparisonEngine.build(repo, corpus_id, index_config_key)`):**
1. Take `worker_slot(repo.jobs.path)`.
2. Call `load_comparison_input` and compute `config_digest` and `snapshot_id`.
3. **Replay:** if `snapshot_id` exists, return the stored payload, decoded and checked against `payload_sha256`. That is zero writes and zero calls.
4. Classify, normalize, then build the matrix, graph, conflicts and unknown summary.
5. Run `invariants.validate(snapshot, input)` (§9.1). On any violation, raise `ComparisonInvariantError` and write nothing.
6. In one `jobs.write()` transaction (`BEGIN IMMEDIATE`):
   - `sequence = COALESCE(MAX(sequence), 0) + 1` for `(session, job, corpus)`;
   - plain `INSERT` into every table;
   - a `UNIQUE` conflict on `snapshot_id` means another build finished first, so re-read and return.
7. Never use `UPDATE`, `DELETE` or `REPLACE` on comparison tables.

**Reads:** `get(snapshot_id)`, `latest(session_id, job_id, corpus_id)` (highest `sequence`), and `history(session_id, job_id, corpus_id)`.

**Payload:** canonical JSON. `created_at` lives only in its column, never in the payload.

**Amended in RC-T06** (gap-filling; no dataset expectation changed):
- **Gap checks read the snapshot only.** The snapshot stores Engine 2's `PaperHandoff` for each scored version (`handoffs`), so `gap_check` needs no database access and gives the same answer for the same `snapshot_id`. `PaperHandoff.validate_gap` is still the only handoff validator; Engine 3 never calls `validate_gap_evidence` directly. The stored handoffs also keep Engine 2's `next_stage`, `screening_status`, `full_text_availability` and `index_status` visible in `show`.
- **R2 on each claim.** `CellClaim.challenged` marks the challenged explicit negative itself, so §7.6 step 3 and INV-03 do not have to re-derive R2.
- **Unknown study or version.** `gap_check` raises `ValueError` for a study or version that is not in the snapshot, rather than returning a check.
- **Invariants.** `invariants.validate(snapshot, input, alias_table)`: INV-07 re-derives anchoring, so it needs the alias table. INV-05 also recomputes `problem` and `combination` counts from the claims (R13).
- **Replay status.** `ComparisonEngine.run(...)` returns `(snapshot, replayed)`, decided inside the worker slot; `build` returns the snapshot only. The CLI reports `replayed` without touching the database outside the lock.
- **Read commands.** `list-corpora` and `show` never create tables; `show` on a database with no snapshots exits 1 with `snapshot_not_found`.
- **Only the disabled normalizer** is accepted by `ComparisonEngine` in v1.

### 7.8 CLI (`python -m research_gap.comparison`)

```powershell
$scope = @("--database", ".local/jobs.sqlite", "--session-id", "<SESSION_ID>", "--job-id", "<JOB_ID>")
python -m research_gap.comparison list-corpora @scope            # corpus_id + document count, read-only
python -m research_gap.comparison build @scope --corpus-id "<CORPUS_ID>"
python -m research_gap.comparison show @scope --corpus-id "<CORPUS_ID>" [--snapshot-id "<ID>"]
```

- `--corpus-id` is always explicit; there is no implicit "latest corpus".
- The index config key comes from the v3 profile lock, the same way as `field_profiles.py:268-270`.
- Output is JSON with IDs, statuses and counts. Quotes appear only in `show`. Nothing is logged except to stdout.

## 8. Frozen evaluation datasets

Each dataset has an ID, `derived_from` (where relevant) and a per-record `origin` of `edge-latency-v1`, `engine3_synthetic` or `engine2_contract_shaped_synthetic`. **Expected outputs are hand-written and reviewed before the code that produces them exists.** Add rows for each dataset to `evaluation/datasets/README.md`.

### 8.1 `edge-latency-comparison-v1.json`

- `derived_from: {"id": "edge-latency-v1", "sha256": "<sha of the v1 file>"}`. The v1 file stays unchanged.
- Studies, versions, documents, passages and both corpora are copied from v1 with `origin: "edge-latency-v1"`.

**Engine 3 claim records**, each with a fixture-authored `clause_support` that passes `clause_issues`:

| Study | Version | Field | Polarity | Value and qualifiers | Evidence | Origin |
|---|---|---|---|---|---|---|
| benchmark | benchmark-v2 | metrics | explicit_negative | "The benchmark did not report latency on a Raspberry Pi 4." metric=`latency`, condition=`Raspberry Pi 4` | `reported-limitation` | from v1 (field mapped from "Raspberry Pi 4 latency reported") |
| benchmark | benchmark-v1 | metrics | explicit_negative | same value | `reported-limitation-preprint` (new passage over identical page text) | engine3_synthetic |
| desktop | desktop-v1 | metrics | supported | "The study reports accuracy on a desktop CPU." metric=`accuracy`, condition=`desktop CPU` | `desktop-finding` (abstract location) | engine3_synthetic (replaces the non-field "Evaluation platform") |
| desktop | desktop-v1 | datasets | unreported | examined `desktop-finding` | — | from v1 (field mapped from "Sample size") |
| counterexample | followup-v1 | metrics | supported | "The same benchmark measured median inference latency over 100 runs on a Raspberry Pi 4." metric=`latency`, condition=`Raspberry Pi 4` | `known-counterexample` | engine3_synthetic |

**Expected outputs per corpus:**

| | `starting-v1` | `expanded-v2` |
|---|---|---|
| Rows | 2 (benchmark, desktop) | 3 |
| benchmark row | `metrics=explicit_negative`; two `CellClaim`s (v2 primary, v1 `duplicate_of`) | same |
| desktop row | `datasets=unreported`; `metrics=supported` | same |
| Other cells | `insufficient_evidence`, with reasons stated | same |
| `latency` (metric) | explicit-negative studies = `[benchmark]` (one study, even though two versions) | supported studies = `[counterexample]`; explicit-negative = `[benchmark]` |
| Conflicts | 0 | 1 `coverage_contrast` (benchmark v2 ↔ counterexample), both evidence sets, `contradiction_asserted=false`, `context_complete=true` |
| Edges | exact list | exact list |

The dataset's README records that the two-analyzed-versions case is **synthetic**: real Engine 2 analyzes one version per study per job. It also records that the `latency` metric qualifier on `counterexample` was chosen for the fixture, so recall for "median inference latency" phrasing is measured separately in `engine3-scenarios-v1`.

### 8.2 `engine3-normalization-labels-v1.json`

At least 60 labeled pairs `{dimension, a, b, same: bool, rationale}`. **At least half are hard negatives**, including:
- ResNet-50/101 and ResNet-18/34;
- BERT-base/large;
- YOLOv5s/v5m;
- Raspberry Pi 3/4;
- top-1/top-5 accuracy;
- mAP@0.5 vs mAP@0.5:0.95;
- FP16/FP32 and INT8/INT4;
- % vs percentage points;
- latency vs throughput;
- CIFAR-10/100;
- ImageNet-1k/21k.

Positives cover formatting variants and every alias-table entry.

### 8.3 `engine3-scenarios-v1.json`

Labeled multi-study scenarios with full expected outputs (matrix statuses, edge list, counts, conflicts, gap checks). Required scenarios:
- scored/acquired version mismatch;
- two analyzed versions with duplicate and non-overlapping claims;
- `cross_version_tension`;
- the older `supported` verdict;
- `fully_supported` with empty clause evidence;
- `possible_conflicts`;
- a tampered citation;
- wrong `index_config_key`;
- on-demand verified and unverified results;
- a challenged negative;
- metadata-only, failed parse and partial parse;
- abstract-only `unreported`;
- screening-only `stated` and `not_stated_in_abstract`;
- different benchmarks (no conflict);
- `finding_polarity_opposition`;
- an explicit-negative finding with a dataset qualifier (no entity edge);
- a "median inference latency" vs "latency" pair (expected: **no** conflict in v1, recorded as a known recall limit);
- a shortlisted study outside the corpus;
- an ambiguous match kept separate.

## 9. Accuracy evaluation

### 9.1 Pre-commit invariants (`invariants.py`, run on every build and every evaluation)

| ID | Invariant | Required |
|---|---|---|
| INV-01 | Every edge's `claim_id` is a `verified` claim, and its `evidence_ids` equal that claim's resolved citation IDs | 100% |
| INV-02 | Every evidence ID belongs to a document in `corpus_id`, and its version equals the edge's `version_id` | 100% |
| INV-03 | No edge, support entry or conflict side comes from an unknown cell, an `unverified` claim or an `audit_only` claim | 0 violations |
| INV-04 | Exactly one `MatrixRow` per `study_id`, and each row has all six fields | 100% |
| INV-05 | Support counts recomputed **independently** from the edge table (a separate, simple implementation in `invariants.py`) equal the stored counts | 0 mismatches |
| INV-06 | Every `original_values` and `raw` string is byte-equal to its source claim or qualifier text | 100% |
| INV-07 | No `NormalizedLabel` group violates the numeric guard, and every label is anchored (§7.2) | 0 violations |
| INV-08 | No conflict has `study_a == study_b`; every conflict has `contradiction_asserted=False` | 0 violations |
| INV-09 | Cells with `unreported`, `insufficient_evidence` or `unavailable` have no claims, evidence or values | 0 violations |
| INV-10 | `usage.model_calls == 0` while `DisabledNormalizer` is active | true |

### 9.2 Evaluation harness (`src/research_gap/comparison_evaluation.py`)

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m research_gap.comparison_evaluation --suite fixtures --output evaluation/results/engine3-fixture-evaluation.json
python -m research_gap.comparison_evaluation --suite real-audit --database <COPY_OF_JOBS_DB> --session-id <S> --job-id <J> --corpus-id <C> --output .local/engine3-real-audit.json
```

The `fixtures` suite loads the datasets from §8, builds `ComparisonInput`s through a fixture loader (and, for the Engine 2-shaped scenarios, through `tests/comparison/seed.py` plus the real adapter), runs the engine against a temporary SQLite database, and scores the results.

| Layer | Metric | How it is computed | Merge gate |
|---|---|---|---|
| **1. Faithfulness to the input** | INV-01 to INV-10 | §9.1 | **All pass** |
| | Replay determinism | Two builds in one process plus one build in a subprocess with a different `PYTHONHASHSEED` give the same `payload_sha256` | **Identical** |
| | Snapshot immutability | The `starting-v1` row's `payload_sha256` is unchanged after building `expanded-v2` and after an input change | **Unchanged** |
| **2. Golden accuracy** | Matrix status accuracy | Exact match per `(study, field)` against expected values | **1.000** |
| | Edge precision / recall | Set comparison of `(relation, source, target, claim, polarity, version, evidence)` | **1.000 / 1.000** |
| | Support counts and conflicts | Exact match | **Exact** |
| | Gap checks | Exact `strength` per expected check | **Exact** |
| **3. Component accuracy** | Normalization merge precision | Among pairs the system merges, the fraction labeled `same` | **1.000** (false merges = 0) |
| | Normalization merge recall | Among `same` pairs, the fraction merged | Reported. Must be 1.000 for pairs covered by the alias table. Uncovered pairs are listed as known under-merges. |
| | Entity anchoring precision | Emitted entity labels that are literally anchored and expected | **1.000** |
| | Entity anchoring recall | Expected entity labels that were emitted | Reported, with misses listed |
| | Conflict precision | Emitted pairs that are expected, with the correct `kind` | **1.000** |
| | Conflict recall | Expected pairs that were emitted | Reported, with misses listed (for example the "median inference latency" limit) |
| | Status-mapping confusion matrix | Engine 2 state → Engine 3 status over every scenario cell | **Diagonal only** |
| **4. Real-data audit** (read-only, on a **copy** of a completed Engine 2 database) | Tier distribution, handoff discrepancies (each listed), unknown summary, runtime | Computed | Reported |
| | Edge support, judged by reviewers | Reviewers check **every** factual edge (or a seeded random sample of ≥50 if more) against its quote using the `evaluation/datasets/README.md` rubric | Reported |
| | Error attribution | Each reviewer-rejected edge is tagged *Engine 2 verifier false accept* or *Engine 3 faithfulness error* | **Engine 3 faithfulness errors = 0**; each one is a blocking bug |
| | Reviews of conflicts and merges | Reviewers check every `ConflictPair` and every alias merge | Reported; any false merge is a blocking bug |

**Reporting rules:**
- Layer 1–3 results go to `evaluation/results/engine3-fixture-evaluation.json`, with commit, dataset IDs and their hashes, `config_digest`, every metric, the list of misses, and runtime.
- Layer 4 runs on a database copy and records **IDs, statuses, counts and reviewer labels only**. No paper text, credentials or private inputs go into the repository. Raw audit output stays in `.local/`.
- Record reviewer identity and any disagreement, independently where feasible (ARCHITECTURE.md).
- Report Layer 4 separately from the controlled fixture results (AGENTS.md).
- Engine 3's end-to-end accuracy can never be better than Engine 2's verifier. The report states both numbers: **faithfulness**, which must be 100%, and **end-to-end edge support**, measured and reported. "Verified" means model-verified.

## 10. Implementation tasks

Run the tasks in order. After each task, run the full offline suite:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

| Task | Deliverable | Tests (all `unittest`, in `tests/comparison/`) | Done when |
|---|---|---|---|
| **RC-T00 · Documentation** | Apply the amendments in §11 to `spec.md`, `plan.md`, `tasks.md`, `verification.md` and `README.md`; link the readiness report and this plan; add the dataset rows to `evaluation/datasets/README.md` | — (review) | Documents match this plan |
| **RC-T01a · Contracts and schema** | `contracts.py`, `repository.py` (schema, insert, reads), `tests/comparison/__init__.py` | `test_contracts.py`: `GraphEdge` rejects empty evidence; factual cells require verified claims; unknown cells reject claims, evidence and values; a conflict within one study is rejected; `contradiction_asserted` must be `False`. `test_repository.py`: migration on a fresh database **and** on a copy of an existing Engine 2 schema; a duplicate `snapshot_id` is a no-op; `sequence` increments; the FK rejects an unknown corpus; `UPDATE` is never issued | Tests pass |
| **RC-T01b · Datasets, adapter and gate** | First author and review the expected outputs in §8 and freeze the datasets; then `seed.py`, `engine2_adapter.py`, `claim_gate.py` | `test_engine2_adapter.py`: slice and index-passage citations resolve; a one-character offset change is rejected; missing stored passage, wrong `config_key` and profile identity mismatch go to `audit_only`; corpus membership filtering; a corpus document without a source raises; a version mismatch yields two `VersionInput`s including the acquired profile; title fallback; **no-write test** (all table row counts and the file hash unchanged); `input_digest` stable across loads and across processes. `test_claim_gate.py`: every row in the §7.1 tables; a handoff discrepancy is recorded; a challenged negative is flagged | Tests pass; datasets frozen |
| **RC-T02 · Normalizer** | `aliases.py`, `normalizer.py` | `canonical_key` variants; every hard negative in `engine3-normalization-labels-v1` stays distinct; an alias entry merging ResNet-50/101 is rejected at load; aliases stay within their dimension; `raw` is byte-preserved; an unanchored label yields no entity; a fake proposal that breaks the guard is dropped; `DisabledNormalizer` makes zero calls | Merge precision = 1.000 on the labeled set |
| **RC-T03 · Matrix** | `matrix.py` | Every row of the §7.3 mapping table; edge-latency rows and statuses for both corpora; primary/duplicate claims for benchmark v1/v2; scored/acquired folding; `cross_version_tension`; metadata-only gives `unavailable`; unknown summary counts | Golden matrix exact |
| **RC-T04 · Graph and counts** | `graph.py`; add `networkx` to `pyproject.toml` (coordinated change) and reinstall | Edges only from verified claims; a rejected edge is logged and siblings survive; the explicit-negative entity-edge rule; on-demand claims give claim edges only; two versions count as one study; query helpers; the NetworkX graph equals the edge table | Golden edges and counts exact |
| **RC-T05 · Conflicts** | `conflicts.py` | `starting-v1` gives 0 pairs; `expanded-v2` gives exactly one `coverage_contrast` with both versions and evidence; different benchmarks give none; `finding_polarity_opposition` sets `requires_review`; `context_complete` flags; no pair within one study; "median inference latency" vs "latency" gives no pair | Golden conflicts exact |
| **RC-T06 · Engine, gaps, replay, CLI** | `gaps.py`, `invariants.py`, `engine.py`, `__main__.py` | `test_gaps.py`: handoff pass-through; acquired version gives `not_handoff_validated`; it cannot establish a gap; two versions count as one study; `universal_absence` rejected. `test_comparison.py`: full build on both corpora; replay makes zero writes and zero calls; a new on-demand result on the same corpus gives a new `sequence` and the old payload is unchanged; an alias-table change gives a new snapshot; a failure injected mid-commit rolls back with no partial rows; an invariant violation aborts the commit; `WorkerBusy` when the lock is held; the CLI `list-corpora`/`build`/`show` on a seeded database | All tests pass |
| **RC-T07 · Evaluation and verification** | `comparison_evaluation.py`, `test_evaluation.py`, `evaluation/results/engine3-fixture-evaluation.json`; a real-data audit if a completed Engine 2 database copy is available; update `verification.md` | Harness metrics match hand computation on a tiny case; layers 1–3 meet every merge gate in §9.2 | §12 definition of done met |

## 11. Documentation amendments to apply in RC-T00

| # | File and section | Amendment |
|---|---|---|
| S1 | `spec.md` RC-07 | "Persist … atomically in SQLite as an immutable snapshot identified by `(session_id, job_id, corpus_id, input_digest, config_digest)`. Re-running with identical Engine 2 inputs and Engine 3 configuration returns the identical committed snapshot with zero writes, duplicate edges, counts or model charges. Changed inputs or configuration create a new snapshot for the same corpus; earlier snapshots are never mutated." |
| S2 | `spec.md` RC-03 | Add the verified-claim gate (§7.1) and the tiers; entity edges only from anchored labels; on-demand claims give claim-node edges only; the field-match rule for explicit-negative entity edges |
| S3 | `spec.md` RC-02 | Labels must be literally anchored in verified clause spans; no fuzzy matching; the numeric guard; the LLM normalizer is disabled in v1 |
| S4 | `spec.md` RC-05 | `ConflictPair.kind` (`coverage_contrast`, `finding_polarity_opposition`); `contradiction_asserted=False`; quantitative contradiction deferred |
| S5 | `spec.md` acceptance criteria | Use `edge-latency-comparison-v1`; "Sample size" becomes `datasets` (`unreported`); the edge-latency pair becomes a `coverage_contrast`; note that dual-version analysis is synthetic and add the scored/acquired case |
| S6 | `spec.md` gap boundary | Acquired-version evidence without a handoff is `not_handoff_validated`: it can support a tentative lead but cannot establish a gap |
| P1 | `plan.md` | Replace with a summary of this plan's layout, contracts, rules and schema |
| P2 | `tasks.md` | Replace with RC-T00 to RC-T07 from §10 |
| P3 | `verification.md` | Add INV-01 to INV-10 and the §9.2 merge gates; add the sign-off checklist from §1 |
| P4 | `README.md` | Link `readiness-report.md` and `final_plan.md` |

## 12. Definition of done (Milestone 6a, comparison half)

- [ ] RC-T00 to RC-T07 are complete, and the full offline suite passes, with counts recorded in `verification.md`.
- [ ] Layers 1–3 of `engine3-fixture-evaluation.json` meet every merge gate in §9.2: faithfulness 100%, golden results exact, false merges 0, conflict precision 1.000.
- [ ] Migration is verified on a fresh database and on an existing Engine 2 database copy.
- [ ] The no-write test shows the adapter leaves Engine 2 data untouched.
- [ ] A real-data audit is recorded with zero Engine 3 faithfulness errors, or its absence is recorded as a limitation.
- [ ] The §1 sign-offs are recorded: the Engine 2 interface, `networkx`, and Engine 4/5 consumers.
- [ ] Limitations are recorded:
  - v1 does not detect quantitative contradictions;
  - there are no broader/narrower aliases, so phrasing such as "median inference latency" misses conflicts;
  - Engine 2 analyzes one version per study per job;
  - live corpus advancement through Engine 5 is unverified;
  - acquired-version evidence is not handoff-validated;
  - Engine 3 accuracy is bounded by Engine 2's model verifier.

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Engine 2 changes its table or payload shape | Engine 2-shaped seeded tests (`seed.py`) built through Engine 2's own write paths fail immediately; `ADAPTER_REVISION` is part of `input_digest` |
| Over-merging labels | Numeric guard, dimension scoping, anchoring, a hard-negative labeled set, INV-07, and a precision gate of 1.000 |
| Under-merging hides real conflicts | Conflict recall is reported with misses listed; alias entries are added only with labeled pairs |
| Non-deterministic payloads | Canonical JSON, sorted collections, and the cross-process `PYTHONHASHSEED` test |
| Concurrent Engine 2 writes during a read | The build holds `worker_slot`; a single snapshot transaction |
| Fitting expected outputs to the code | Expected outputs are hand-authored, reviewed and frozen before implementation (§3.7); any change needs a new dataset ID |
| Engine 2 verifier false accepts | Faithfulness and end-to-end accuracy are reported separately; the verifier identity (`PaperProfile.support_checker`) is kept in the snapshot diagnostics |

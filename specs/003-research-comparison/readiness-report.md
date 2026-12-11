# Engine 3 (Research Comparison): implementation-readiness report

**Status:** Investigation only. Awaiting project-owner review. No Engine 3 code exists yet.
**Prepared:** 2026-12-11, on branch `feature/engine-3` at commit `522cde8`.

**Overall: PARTIALLY READY.** Engine 2 has everything Engine 3 needs, but much of it is not in the shape the Engine 3 spec assumes. Before RC-T01 starts, a read-only adapter has to be defined and a handful of spec decisions settled.

This was a read-only investigation. Nothing was created, modified, installed, migrated or committed while investigating, and the test suite was not run.

In this report, **Spec** means what the documentation requires, **Code** means what the code actually does, and **Recommend** is a proposal awaiting approval.

---

## 1. What was inspected

| Area | Files |
|---|---|
| Engine 3 documentation | `specs/003-research-comparison/{README,spec,plan,tasks,verification}.md`. All five exist. |
| Project documentation | `AGENTS.md`, `ARCHITECTURE.md`, `ROADMAP.md`, `specs/002-research-understanding/{developer-guide,tasks}.md`, `specs/005-evidence-verification/spec.md` |
| Shared contracts | `src/research_gap/contracts.py`, `fixture.py`, `evaluation/datasets/edge-latency-v1.json` |
| Engine 2 code | `understanding/{contracts,field_profiles,strategy_contracts,strategy_store,strategy_engine,strategy_workflow,strategy_batches,on_demand,preliminary,claim_support,repository}.py` |
| Acquisition, retrieval and discovery | `acquisition/{contracts,repository,service}.py`, `rag/{contracts,store,provenance,chunker}.py`, `discovery/{contracts,ranking}.py` |
| Persistence and tests | `jobs/{repository,worker}.py`, `pyproject.toml`, `tests/test_gap_evidence.py`, `tests/test_on_demand.py`, plus a scan of test conventions |

There is no Engine 3 code, no `tests/comparison/` folder, and no shared producer/consumer handoff fixture. RU-T01 requires one ("Both producer and consumer validate the same fixture", `specs/002-research-understanding/tasks.md:7`).

## 2. Engine 3 specification summary

**Spec:** Engine 3 reads validated `PaperProfile`s for one `CorpusSnapshot`. It normalizes labels while keeping the original wording, and builds:

- a matrix with one row per `study_id`;
- a NetworkX `MultiDiGraph` with typed, evidence-backed edges;
- support counts based on distinct studies;
- `ConflictPair`s.

Each `ComparisonSnapshot` is persisted atomically, keyed by `(job_id, corpus_id)`, and is immutable once written.

| ID | Requirement |
|---|---|
| RC-01 | Session and corpus scoping; each study counted once; preprint and published versions folded into one row; the exact cited `version_id` kept |
| RC-02 | Normalization by deterministic rules, then an alias table, then an optional LLM; originals kept; ResNet-50 and ResNet-101 stay distinct |
| RC-03 | Factual edges only from validated extractions, each carrying `study_id`, `version_id`, `corpus_id`, `polarity` and non-empty `evidence_ids` |
| RC-04 | `unreported`, `insufficient_evidence` and `unavailable` stay explicit; an unknown never becomes a negative |
| RC-05 | Conflicts between studies whose contexts are comparable, with both sides' evidence |
| RC-06 | A snapshot per corpus that is never mutated; rebuilding for a new corpus leaves earlier snapshots untouched |
| RC-07 | Atomic SQLite persistence; replay is idempotent, with zero duplicate edges and zero extra model charges |

The gap-evidence boundary (`spec.md:69-75`) also requires calling `PaperHandoff.validate_gap`, showing verbatim quotes with page or abstract location, and requiring two distinct studies for an "established" gap.

## 3. What Engine 2 actually produces

| # | Artifact | Where it is stored | How to read it |
|---|---|---|---|
| A | Discovery shortlist `DiscoveryResult.selected: RankedStudy[]`, with all `Record` versions and `ambiguous_matches` | job record | `jobs.view(ids).discovery` (used by `preliminary._shortlist`) |
| B | `AcquisitionOutcome`: `PaperVersion` and `SourceDocument` for the one acquired version per study | `source_documents` | `AcquisitionRepository.get(study_id)` |
| C | `CorpusSnapshot` | `corpus_snapshots(session_id, job_id, corpus_id, document_ids)` | direct SELECT (no read-only getter exists) |
| D | Abstract screening `PreliminaryRun` | `engine2_strategy_plans` (`@screening` / `result`) | `load_preliminary_profiles(repo)` |
| E | Comprehensive profile `StrategyProfile` (wraps `PaperProfile` and `CheckedClaim[]`) | `engine2_strategy_profiles` (strategy `'C'`) | `StrategyStore.decode_profile(payload)` (static) |
| F | On-demand `EvidenceResult` | `engine2_strategy_plans` (strategy `on_demand`, operation `evidence-*:result`) | direct SELECT plus `EvidenceResult.model_validate` |
| G | Index passages | `passages(…, config_key, passage_id, payload)` | SELECT |
| H | Canonical analysis slices (cited by strategy C batches) | `engine2_strategy_slices` | SELECT |
| I | Readiness summary `UnderstandingHandoff` / `PaperHandoff` | derived, not stored | `load_paper_handoff(repo, index_config_key=…)` |
| — | Legacy `paper_profiles` from the older `engine.py` path | `understanding/repository.py:50-57` | The handoff does not use it. **Recommend:** ignore it. |

## 4. Engine 2 schemas and field names

**Shared, in `contracts.py`:**

- `Study(id, title)` at line 31.
- `PaperVersion(id, study_id, kind: preprint|published|unknown, peer_reviewed, providers)` at lines 41-46.
- `SourceDocument(id, session_id, version_id, availability: full_text|abstract_only|metadata_only, parsing: parsed|partial|failed|not_attempted, pages, abstract, representation_id)` at lines 49-71.
- `Passage(id, study_id, document_id, page, start, end, quote, representation_id, region_id)` at lines 74-89. It has **no `version_id`**; the version is reached through `document_id`.
- `CorpusSnapshot(id, document_ids)` at lines 92-94.
- `Extraction(study_id, field, status: supported|explicit_negative|unreported|insufficient_evidence, value, examined_passage_ids, evidence_ids)` at lines 97-116. Its validators:
  - factual statuses need both a value and evidence;
  - unknown statuses cannot carry a value or evidence;
  - `unreported` needs `examined_passage_ids`;
  - evidence must be a subset of the examined passages.

  It has **no `version_id` and no `unavailable` status**.

**Engine 2, in `understanding/contracts.py`:**

- `ResearchField` covers `problem, methods, datasets, metrics, findings, limitations` (lines 10-11).
- `FieldStatus` is `stated | not_stated_in_abstract | source_limited | not_found_in_full_text | rejected_by_verifier` (lines 14-15).
- `EvidenceLevel` is `none | abstract | full_text | verified` (line 16).
- `FieldEvidence(status, evidence_level, reason, support_verdict)` at lines 19-23.
- `PrincipalResult(kind, value, comparator, metric, magnitude, quote, evidence_ids)` at lines 26-46.
- `CheckedField(extraction, diagnostics, expanded, evidence)` at lines 83-87.
- `PaperProfile` at lines 90-111 has:
  - identity: `session_id, job_id, study_id, version_id, document_id, corpus_id`;
  - provenance: `model, support_checker, configuration`;
  - source state: `availability, parsing, evidence_source, evidence_level, status: complete|partial|unavailable`;
  - content: `fields: dict[ResearchField, CheckedField]`, `principal_result`;
  - coverage: `source_reason, representation_id, unevaluated_pages`.

**Claims, in `strategy_contracts.py`:**

- `ProposedClaim(subject, attribute, value, qualifiers, polarity: positive|explicit_negative, evidence_ids)` at lines 75-87.
- `Qualifier.name` is one of `dataset, population, split, metric, unit, comparator, condition, method, timepoint, scope` (lines 69-72). There is **no platform or hardware qualifier**.
- `CheckedClaim(id, field, assertion, verdict, citations: Passage[], origins, observations, possible_conflicts, principal, clause_support)` at lines 171-181.
- `StrategyProfile(strategy, profile, claims, planned/examined/unexamined_source_slices, diagnostics, …)` at lines 201-212.

**On-demand results:** `EvidenceResult(study_id, version_id, request_id, status: verified|evidence_found_unverified|unresolved, claim, citations, verdict, clause_support, uncovered_parts, scope_qualifiers, field, index_config_key, pending, …)` at `on_demand.py:69-94`. It has **no polarity and no corpus_id**.

**Handoff, in `field_profiles.py`:**

- `PaperHandoff(study_id, version_id, acquired_version_id, version_mismatch, next_stage, screening_status, full_text_availability, index_status, verified_claim_count, evidence_level, fields: dict[field, FieldEvidence], explicit_negatives)` and `validate_gap()` at lines 65-84.
- `UnderstandingHandoff(session_id, job_id, index_config_key, papers)` at lines 87-91. It has **no corpus_id**.

**Screening, in `preliminary.py`:** `AbstractSpan(version_id, abstract_sha256, start, end, quote)` at lines 26-31, and `PreliminaryPaper.fields: dict[field, PreliminaryObservation(value, evidence: AbstractSpan) | None]` at lines 34-61. Abstract spans have **no passage ID**.

### Engine 2 facts that change the Engine 3 design

1. **Each field holds one value.** `_publish` keeps only `supported[0]` per field (`strategy_engine.py:601`), so `Extraction.value` is a single sentence-level claim of up to 600 characters. Other qualifying claims exist only in `StrategyProfile.claims`.
2. **The field-level `supported` status is not trustworthy on its own.** It can come from an older `"supported"` verdict (`ACCEPTED_SUPPORT`, `strategy_contracts.py:13`). The handoff accepts a claim only if `verdict == "fully_supported" and clause_support and citations and not possible_conflicts` (`field_profiles.py:138-141`). Engine 3 must apply the same per-claim gate.
3. **Evidence IDs come from two namespaces.** Strategy C batch citations are canonical slices (`strategy_batches.py:29`, table `engine2_strategy_slices`). Follow-up and on-demand citations are index passages (`passages`, keyed by `config_key`).
4. **One analyzed version per study per job.** `source_documents` has `PRIMARY KEY (session_id, job_id, study_id)` (`acquisition/repository.py:43`), and `run_strategies` raises "compare one version per study" (`strategy_workflow.py:36-37`).
5. **Engine 3 must not construct `StrategyStore`.** Its constructor writes: it inserts a run row and flips `pending` calls to `unresolved` (`strategy_store.py:57-65`). `AcquisitionRepository.summary()` also writes (`INSERT OR IGNORE` into `corpus_snapshots`, lines 187-189). `investigate_paper` uses `repo.summary()` as well.

## 5. Compatibility matrix

| Req | Class | What exists in code | What is missing or needs adapting |
|---|---|---|---|
| **RC-01** | **ADAPTER_REQUIRED** | Session/job scoping is on every table. `study_id` is a deterministic `uuid5` of the arXiv family or DOI; Engine 1 already groups preprint and published versions (`discovery/ranking.py:70-136`). Title-only matches are recorded in `ambiguous_matches` and **not** merged (lines 118-121). Version kind and `peer_reviewed` come from `Record` (`acquisition/service.py:201-206`). | Two analyzed full-text versions of one study cannot happen in one job (fact 4). In real data, the two-version case is **the scored version's abstract screening plus a different acquired version's full-text profile** (`version_mismatch`). The handoff drops the acquired-version profile (`field_profiles.py:136-137` requires `profile.version_id == scored`), so Engine 3 must read it directly. The spec's `benchmark-v1`/`benchmark-v2` case is fixture-only. |
| **RC-02** | **PARTIALLY_SUPPORTED** | Verbatim originals exist: `Extraction.value`, and `ProposedClaim.subject/attribute/value/qualifiers`. | Engine 2 emits **sentence-level claims, not atomic labels**. Usable label candidates exist only on strategy C claims (subject, plus qualifiers of type `method`, `dataset` or `metric`); on-demand results and screening have free text only. There is no alias table. An LLM normalizer would be a provider-scope change, which needs owner approval under AGENTS.md. |
| **RC-03** | **PARTIALLY_SUPPORTED** | Strategy C `CheckedClaim`s carry full `Passage` citations, `clause_support` and `polarity`. `resolve_hit` (`rag/provenance.py:8-26`) checks study, version, document, offsets and quote. | Claim-node edges (`REPORTS_FINDING`, `REPORTS_LIMITATION`, `ADDRESSES`) only need an adapter. Entity edges (`USES_METHOD`, `EVALUATED_ON`, `MEASURES`) depend on RC-02 label derivation. On-demand results have **no polarity**, so they cannot safely create entity-presence edges. |
| **RC-04** | **ADAPTER_REQUIRED** | `Extraction.status` (4 values), `FieldStatus` (5 values), `availability`/`parsing`, `PaperProfile.status`, and the handoff's `index_status` and `screening_status` all exist. | `unavailable` has to be derived (see section 10). Screening-only `not_stated_in_abstract` has no `examined_passage_ids`, so it cannot honestly become `unreported`. |
| **RC-05** | **PARTIALLY_SUPPORTED** | Strategy claims have polarity and structured `dataset`/`metric`/`condition` qualifiers. Engine 2 already flags conflicts *within* one paper (`possible_conflicts`, `_claim_scope` at `strategy_engine.py:79-83`). | There is no platform dimension. Quantitative direction and magnitude exist only on `principal_result`. **The acceptance fixture has no extraction for `counterexample`** (`edge-latency-v1.json:158-191`; only the passage `known-counterexample` exists). |
| **RC-06** | **PARTIALLY_SUPPORTED** | `corpus_id = sha256(session, job, sorted document_ids)` and is inserted with `INSERT OR IGNORE`, so it is immutable and content-addressed (`acquisition/repository.py:177-185`). Old profiles keep their own `corpus_id`, and `StrategyStore.profile` refuses a different one. | `corpus_snapshots` has no ordering or lineage, and intermediate snapshots are minted on every document commit. **On-demand evidence can change without the corpus_id changing.** Engine 2 cannot currently re-run strategy C over a grown corpus in the same job: the paper manifest check raises (`strategy_workflow.py:47-50`). Live corpus advancement is therefore **UNVERIFIED**; Engine 5 does not exist yet. |
| **RC-07** | **ADAPTER_REQUIRED** | Conventions exist: `JobRepository.write()` uses `BEGIN IMMEDIATE`, schemas use `CREATE TABLE IF NOT EXISTS`, IDs use `stable_key`, and mutations take the `worker_slot` lock. | There are no comparison tables. The `(job_id, corpus_id)` key is insufficient: it lacks `session_id` and an input digest (section 11). There is no Engine 3 model ledger. That is harmless while the LLM is disabled, but one is required before enabling it. |

## 6. Proposed adapter architecture (Recommend)

Add a new module, `src/research_gap/comparison/engine2_adapter.py`. It is read-only and changes nothing in Engine 2 or the shared contracts.

```text
load_comparison_input(jobs, ids, corpus_id, index_config_key) -> ComparisonInput
 1. corpus_snapshots WHERE (session, job, corpus_id)          → document_ids (missing → error)
 2. jobs.view(ids).discovery (status completed)               → RankedStudy versions, titles, kinds, ambiguous_matches
 3. source_documents for scope, keep document_id ∈ corpus     → AcquisitionOutcome per study
 4. engine2_strategy_profiles strategy='C', doc ∈ corpus      → StrategyStore.decode_profile (static only)
    check (session, job, document, study, version==acquired_version_id)
 5. engine2_strategy_plans strategy='on_demand', 'evidence-%:result',
    index_config_key match, study/version == acquired        → EvidenceResult (all statuses kept for audit)
 6. load_preliminary_profiles(repo)                           → screening observations + AbstractSpans
 7. load_paper_handoff(repo, index_config_key)                → readiness + validate_gap (scored version only)
 8. resolve every citation: passages(config_key) OR engine2_strategy_slices → resolve_hit(outcome, …, stored);
    abstract spans → resolve_abstract_span. Unresolvable → claim demoted to audit with reason.
 9. input_digest = stable_key(all consumed payloads, index_config_key, adapter revision)
```

**Rules for the adapter:**

- Do not construct `StrategyStore` or `PassageIndex` (it needs Chroma and an embedder).
- Do not call `repo.summary()`, `run_*` or `investigate_paper`.
- Use only strategy `'C'`, which is the approved path the handoff uses. Strategies A and B are experiment arms.
- Filter Engine 2 records by **corpus membership** (`document_id ∈ corpus.document_ids`), not by `profile.corpus_id == corpus_id`. Keep `profile.corpus_id` as `analysis_corpus_id` provenance.
- Studies on the shortlist with no document in the corpus produce no row; they appear in the coverage summary instead.

**Tables read:** `corpus_snapshots`, `source_documents`, `document_indexes`, `passages`, `engine2_strategy_profiles`, `engine2_strategy_plans`, `engine2_strategy_slices`, and the job's discovery record. All reads are SELECTs in a single deferred read transaction, the same approach `load_paper_handoff` uses.

**A note on "read-only":** constructing `AcquisitionRepository` or `JobRepository` runs `CREATE TABLE IF NOT EXISTS`. Every module already does this. It is harmless on an Engine 2 database, but it is DDL.

## 7. Proposed internal contracts (Recommend)

These are additions to the plan's contract list. Each would subclass `research_gap.contracts.Contract` (frozen, `extra="forbid"`), so no shared file changes.

| Contract | Fields |
|---|---|
| `CitedSpan` | `evidence_id`, `kind` (`index_passage`, `analysis_slice` or `abstract_span`), `study_id`, `version_id`, `document_id`, `page`, `start`, `end`, `quote` (verbatim), `representation_id`, `region_id` |
| `VerifiedClaim` | `claim_id`, `study_id`, `version_id`, `document_id`, `field`, `origin` (`strategy_C` or `on_demand`), `value` (verbatim), `subject`, `attribute`, `qualifiers`, `polarity` (`supported`, `explicit_negative` or `None`), `clause_support`, `evidence_ids`, `analysis_corpus_id` |
| `AuditClaim` | Same shape as `VerifiedClaim`, plus `verdict` and `exclusion_reason` (for example `partially_supported`, `legacy_supported_verdict`, `possible_conflicts` or `citation_unresolved`) |
| `VersionInput` | `version_id`, `role` (`scored` or `acquired`), `kind`, `peer_reviewed`, `title`, `availability`, `parsing`, `index_status`, `profile_status`, `field_states: dict[field, FieldEvidence]` |
| `StudyInput` | `study_id`, `versions`, `ambiguous_with` |
| `ComparisonInput` | `session_id`, `job_id`, `corpus_id`, `document_ids`, `index_config_key`, `engine2_configuration`, `input_digest`, `studies` |

**Changes to the plan's own contracts:**

- `MatrixCell` gains:
  - `field_state` (Engine 2's `FieldStatus`);
  - `evidence_level`;
  - `reason`;
  - `observations` (unverified abstract screening, shown but never treated as factual);
  - `audit_claim_ids`;
  - `analysis_corpus_id`.
- `GraphNode` (missing from the plan's table) gets `kind` (`study`, `claim`, `method`, `dataset`, `metric` or `problem`), `canonical` and `raw_labels`.
- `GraphEdge` gains `claim_id`.
- `ConflictPair` gains `kind` (`polarity` or `quantitative_review`).
- `ComparisonSnapshot` gains `input_digest`, `index_config_key` and the Engine 2 configuration.

## 8. Evidence and provenance mapping

| Engine 3 target | Engine 2 source | Transformation |
|---|---|---|
| `MatrixCell.original_values` | `VerifiedClaim.value` for all qualifying claims in the field; otherwise `Extraction.value` | None; stored verbatim |
| `MatrixCell.evidence_ids` | `CheckedClaim.citations[].id`, `EvidenceResult.citations[].id` | Copied directly, after `resolve_hit` succeeds |
| `MatrixCell.examined_passage_ids` | `Extraction.examined_passage_ids` | Direct |
| `version_id` for a cell or edge | `PaperProfile.version_id` (= `acquired_version_id`) / `EvidenceResult.version_id` | Direct. `Passage` has no version, so it is joined through `document_id` → `SourceDocument.version_id` |
| page, offsets, quote | `Passage.page/start/end/quote/region_id` | Direct. `page=None` means an abstract location and is shown explicitly |
| abstract screening citation | `AbstractSpan` | Gets a namespaced, deterministic ID `stable_key("abstract-span", study, version, sha256, start, end)`. This is content-addressed, not invented, and **never used for a factual edge** |
| `polarity` | `ProposedClaim.polarity` | `positive` → `supported`; `explicit_negative` → `explicit_negative`. On-demand results get `None` |
| graph edge `corpus_id` | the comparison's `corpus_id` | Membership-checked. The analysis corpus is kept separately |

**Factual-edge gate:** an edge requires a `VerifiedClaim` that passes all of these. Anything else becomes an `AuditClaim` with its reason.

- `verdict == "fully_supported"`;
- `clause_support` is non-empty;
- citations are non-empty and every one resolves;
- no `possible_conflicts`;
- for on-demand results: `status == "verified"`, a matching `index_config_key`, and a version equal to the acquired version.

This mirrors `field_profiles.py:138-141` and lines 186-202.

**Entity labels:** take `subject` or a `method`/`dataset`/`metric` qualifier as an entity label **only if it appears (after `normalize_quote`) in the verified `value` or in a cited clause span**. This follows Engine 2's own `verified_component` rule (`strategy_engine.py:639-640`). Otherwise the claim connects only to a claim node.

## 9. Study identity and paper-version mapping

- **Row key:** `RankedStudy.id` (= `study_id`). It is never re-derived from title or DOI. `ambiguous_matches` pairs stay as separate rows, flagged for review.
- **Row display metadata:** prefer the `Record` with `peer_reviewed is True`, else one whose kind is published (using the same mapping as `acquisition/service.py:203-204`), else the scored version. **Recommend:** copy this mapping into Engine 3 with a test that pins it, rather than editing `acquisition/service.py`.
- **`MatrixRow.version_ids`:** `{scored_version_id, acquired_version_id}`, each tagged with its role.
- **Cells:** the acquired version's verified claims take precedence for factual status. Scored-version screening observations stay visible as `observations` on their own `version_id`.
- **Support counts:** `len({study_id})` over factual edges.
- **`validate_gap`:** only exists for the scored version. When `version_mismatch` is true, the acquired version's claims have no `PaperHandoff`, so Engine 3 must not report `verified_basis` from the handoff for them. This is an open question (section 12).

## 10. Unknown and unavailable status mapping

**Recommend:** use this mapping. It always resolves toward the weaker claim and never produces a negative.

| Engine 2 state | Engine 3 `MatrixCell.status` | Kept on the cell |
|---|---|---|
| Qualifying `VerifiedClaim`, polarity positive | `supported` | `evidence_ids`, `version_id` |
| Qualifying `VerifiedClaim`, polarity `explicit_negative` | `explicit_negative` | same |
| `Extraction.status=unreported` + `not_found_in_full_text` | `unreported` | `examined_passage_ids` |
| `Extraction.status=supported`, but the claim fails the gate (legacy or unresolved verdict) | `insufficient_evidence` | `reason="claim_not_fully_verified"`, the `AuditClaim` |
| `rejected_by_verifier` | `insufficient_evidence` | `field_state` and the `AuditClaim` |
| `source_limited` | `insufficient_evidence` | Engine 2's `reason` |
| Screening only, `stated` (abstract) | `insufficient_evidence` | `observations` (shown as abstract, unverified) |
| Screening only, `not_stated_in_abstract` | `insufficient_evidence` (**not** `unreported`, because no examined passage IDs exist) | `reason="not_captured_in_abstract_screening"` |
| `metadata_only`, `parsing=failed` with no abstract, no profile and no screening, or `PaperProfile.status=unavailable` | `unavailable` | `availability`, `parsing`, `source_reason` |

None of these unknown states creates an edge, a `ConflictPair` side, or a support count.

## 11. Database and persistence

- **Recommend: change the snapshot key.** The plan's key `(job_id, corpus_id)` would return a stale snapshot after a new on-demand verification inside the same corpus. The developer guide (`developer-guide.md:113`) requires "New evidence should produce a new snapshot". Use `PRIMARY KEY (session_id, job_id, corpus_id, input_digest)`, where `input_digest` also includes the alias-table version and normalizer config.
- **Tables:** `comparison_snapshots`, `comparison_edges`, `comparison_aliases`, `comparison_conflicts` and `comparison_attempts`, all created with `CREATE TABLE IF NOT EXISTS` in `comparison/repository.py`. Add a foreign key `(session_id, job_id, corpus_id)` → `corpus_snapshots`.
- **Writes:** plain `INSERT` (never `OR REPLACE`) in one `jobs.write()` transaction, under `worker_slot`.
- **Replay:** if a row with the same digest exists, return it and do zero model work.
- **Model ledger:** reserve in `comparison_attempts` before any dispatch and mark interrupted attempts `unresolved`, following the `StrategyStore.reserve`/`settle` pattern. This is not needed while the LLM is disabled.
- **Migration checks** (AGENTS.md): test on a fresh database and on a copy of an Engine 2 database, as `test_acquisition.py:178-190` does.
- **Dependency:** `networkx` is not in `pyproject.toml` (line 9). Adding it is a shared-file change that needs coordination.

## 12. Gaps, risks and open questions

1. **The spec's acceptance fixture can't drive the acceptance cases as written.** `edge-latency-v1` holds raw `Extraction`s with non-standard field names (`"Raspberry Pi 4 latency reported"`, `"Sample size"`, `"Evaluation platform"`). These do not fit `PaperProfile.fields`, which only accepts the six research fields, and `counterexample` has **no extraction**. **Recommend:** an Engine 3-owned fixture under `tests/comparison/fixtures/` that reuses the frozen passages, maps them to the six fields, and **explicitly adds** a fixture-only supported claim for `counterexample`, labeled as test data. The RC-04 "Sample size" case needs either a mapping or a spec amendment. **Owner decision needed.**
2. **The RC-05 conflict in the acceptance case is not a contradiction.** The benchmark says it "did not report latency"; the counterexample says it "measured latency". Both statements can be true. This is a reporting/coverage polarity conflict, so the recommendation is `ConflictPair.kind="polarity"`, surfacing it without calling it a contradiction. Contradictory quantitative findings would be limited to `principal_result` (comparator, metric, magnitude) and flagged only for review.
3. **Label derivation (RC-02).** Pulling entity labels out of verified claim text sits close to "Engine 3 does not extract claims". The verbatim-component rule in section 8 is the proposed safe line. **Owner decision needed.**
4. **On-demand results have no polarity.** Proposed: they create claim-node edges only, never entity edges.
5. **The LLM normalizer needs provider-scope approval.** Proposed: implement only the interface and a fake adapter, disabled by default.
6. **Snapshot key change** (section 11) differs from RC-07 as written. **Owner decision needed.**
7. **Corpus advancement end to end:** Engine 2's strategy C manifest guard blocks analyzing new studies in the same job, and it's unclear whether Engine 5 will use the same job. Engine 3 can be built and tested against fixtures, but live RC-06 stays UNVERIFIED until Engine 5 exists.
8. **`validate_gap` covers the scored version only**; the acquired version has no handoff validation. Engine 3 could treat such evidence as tentative unless the owner decides otherwise.
9. **RU-T01 shared fixture is missing.** RC-T01 formally depends on it.
10. **Residual verifier risk:** "Verified" means model-verified, with a 2-of-7 false-accept history and production acceptance still open. Engine 3 should carry the verifier identity (`support_checker`) on edges.

## 13. Recommended changes to plan.md and tasks.md, and implementation sequence

**Proposed plan changes** (not yet applied):

- add the Engine 2 adapter;
- strategy C only;
- filter by corpus membership;
- add `input_digest` and `session_id` to the snapshot key;
- the extended `MatrixCell`, `GraphNode` and `ConflictPair` fields;
- the status mapping in section 10;
- add `tests/comparison/__init__.py` so `discover -s tests` picks the tests up;
- document the `networkx` shared-dependency change.

**Sequence:**

| Step | Content | Key tests |
|---|---|---|
| **RC-T01** | `comparison/contracts.py`, including the adapter input contracts from section 7; `repository.py` schema; **`engine2_adapter.py`**; Engine 3 fixture bundle. Proposed split: RC-T01a for contracts and schema, RC-T01b for the adapter. | Rejection of empty `evidence_ids`; unknown statuses refuse evidence; adapter on a temporary DB filled with real Engine 2 payload shapes (slice and passage citations, version mismatch, legacy `supported` verdict, broken citation, corpus membership); migration on fresh and copied databases |
| **RC-T02** | Deterministic normalizer and alias table; LLM interface with a fake adapter only | ResNet-50 vs ResNet-101 stay distinct; "Raspberry Pi 4B" and "Raspberry Pi 4" merge only through the alias table; originals preserved |
| **RC-T03** | Matrix folding and status mapping | One row per study, both from the scored+acquired real-world case and the preprint+published fixture; every row in the section 10 table |
| **RC-T04** | NetworkX graph, factual-edge gate, entity-label rule, distinct-study counts | No edges from unknowns or audit claims; two versions of one study count once |
| **RC-T05** | Conflict detector with polarity and quantitative-review kinds | edge-latency-derived `benchmark` vs `counterexample` with both sides' evidence; different benchmarks give no conflict |
| **RC-T06** | `ComparisonEngine`, rebuild from `starting-v1` to `expanded-v2`, replay | Earlier snapshot unchanged; replay makes zero writes and zero calls; a digest change creates a new snapshot |

## 14. Readiness: **PARTIALLY READY**

- **Already usable:** study identity, version identity, source coverage, citation provenance (`resolve_hit`, `resolve_abstract_span`), verified-claim records, and immutable corpus IDs. Engine 3 can consume them without modifying Engine 2.
- **Must be settled before RC-T01:**
  1. adopt the read-only adapter (section 6);
  2. decide on the Engine 3 fixture and acceptance amendments (gaps 1–2);
  3. approve the label-derivation rule (gap 3);
  4. approve the snapshot key change (gap 6);
  5. confirm the `networkx` dependency and that the LLM normalizer stays disabled.
- **Stays unverified until Engine 5 exists:** live corpus advancement (RC-06).

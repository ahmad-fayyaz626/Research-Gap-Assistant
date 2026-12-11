# Engine 3 — verification and handoff

**Status:** RC-T00 (documentation), RC-T01a (contracts and schema), RC-T01b (frozen datasets, Engine 2 adapter, claim gate and seed) RC-T02 (normalizer; merge precision 1.000) RC-T03 (matrix; golden matrix exact) RC-T04 (graph and counts; golden edges and counts exact), RC-T05 (conflicts; golden conflicts exact), RC-T06 (engine, gap checks, invariants, replay, CLI; golden gap checks exact) and RC-T07 layers 1–3 (evaluation harness; all 17 merge gates pass) are complete; see the run log. The layer 4 real-data audit has not been run: it needs a completed live Engine 1/2 job.

The [final plan](final_plan.md) defines the accuracy evaluation (§9) and the definition of done (§12). This page records the checks, the gates, and every run.

## How Engine 3 works

```text
Saved Engine 2 records for one corpus_id (read-only adapter, under worker_slot)
  -> Claim gate: verified | unverified | audit_only
  -> Anchored, guarded label normalization (originals preserved; LLM normalizer disabled)
  -> Matrix (1 row per study_id) + NetworkX MultiDiGraph (edges from verified claims only)
  -> Distinct-study support counts + conflict pairs (coverage_contrast, finding_polarity_opposition)
  -> Pre-commit invariants (INV-01 to INV-10)
  -> Immutable SQLite snapshot: snapshot_id = (session, job, corpus, input_digest, config_digest)
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| RC-V01 · Single-study counting | `benchmark-v1` and `benchmark-v2` give 1 matrix row and count once (`latency` explicit-negative studies = `[benchmark]`), with the v2 claim primary and the v1 claim kept as `duplicate_of` with its own citation. A scored/acquired version mismatch gives one row with both versions and their roles. | RC-01 |
| RC-V02 · Normalization fidelity | `Raspberry Pi 4B` and `Raspberry Pi 4` share one `condition` label while both originals stay visible. `ResNet-50` and `ResNet-101`, and every hard negative in `engine3-normalization-labels-v1`, stay distinct. An alias entry that breaks the numeric guard is rejected at load. Unanchored labels give no entity. | RC-02 |
| RC-V03 · Evidence-backed graph | Every factual edge comes from a `verified` claim and carries non-empty `evidence_ids` inside `corpus_id` with the edge's `version_id`. `unverified` and `audit_only` claims and unknown cells create zero edges. A rejected edge is logged and its siblings survive. | RC-03, RC-04 |
| RC-V04 · Conflict surfacing | `starting-v1` gives no conflicts. `expanded-v2` gives exactly one `coverage_contrast` between `benchmark` (`benchmark-v2`) and `counterexample` (`followup-v1`) with both evidence sets, `contradiction_asserted=false` and `context_complete=true`. | RC-05 |
| RC-V05 · Corpus evolution & replay | Building `expanded-v2` leaves the `starting-v1` snapshot's `payload_sha256` unchanged. Replay with identical inputs and configuration makes zero writes and zero model calls. A changed input or alias table gives a new snapshot with the next `sequence`. | RC-06, RC-07 |
| RC-V06 · Gap routing | A scored version returns the `PaperHandoff.validate_gap` result. A different acquired version returns `not_handoff_validated` and cannot establish a gap. Two versions of one study count once. | Gap evidence boundary |
| RC-V07 · Adapter writes nothing | After `load_comparison_input`, every table's row count and the database file hash are unchanged. | Decision A |

## Invariants

The pre-commit validator (`comparison/invariants.py`) runs on every build and every evaluation. Any violation raises `ComparisonInvariantError` and nothing is written.

| ID | Invariant | Required |
| --- | --- | --- |
| INV-01 | Every edge's `claim_id` is a `verified` claim, and its `evidence_ids` equal that claim's resolved citation IDs | 100% |
| INV-02 | Every evidence ID belongs to a document in `corpus_id`, and its version equals the edge's `version_id` | 100% |
| INV-03 | No edge, support entry or conflict side comes from an unknown cell, an `unverified` claim or an `audit_only` claim | 0 violations |
| INV-04 | Exactly one `MatrixRow` per `study_id`, each with all six fields | 100% |
| INV-05 | Support counts recomputed independently from the edge table equal the stored counts | 0 mismatches |
| INV-06 | Every `original_values` and `raw` string is byte-equal to its source claim or qualifier text | 100% |
| INV-07 | No `NormalizedLabel` group violates the numeric guard, and every label is anchored | 0 violations |
| INV-08 | No conflict has `study_a == study_b`; every conflict has `contradiction_asserted=False` | 0 violations |
| INV-09 | `unreported`, `insufficient_evidence` and `unavailable` cells have no claims, evidence or values | 0 violations |
| INV-10 | `usage.model_calls == 0` while `DisabledNormalizer` is active | true |

## Merge gates

From `python -m research_gap.comparison_evaluation --suite fixtures` (final plan §9.2).

| Layer | Metric | Merge gate |
| --- | --- | --- |
| 1 · Faithfulness | INV-01 to INV-10 | All pass |
| | Replay determinism (same process and a subprocess with a different `PYTHONHASHSEED`) | Identical `payload_sha256` |
| | Snapshot immutability | `starting-v1` payload unchanged |
| 2 · Golden accuracy | Matrix status accuracy | 1.000 |
| | Edge precision / recall | 1.000 / 1.000 |
| | Support counts, conflicts, gap checks | Exact |
| 3 · Component accuracy | Normalization merge precision | 1.000 (0 false merges) |
| | Normalization merge recall | Reported; 1.000 for alias-table pairs; misses listed |
| | Entity anchoring precision | 1.000 |
| | Conflict precision | 1.000 |
| | Conflict recall, anchoring recall | Reported; misses listed |
| | Status-mapping confusion matrix | Diagonal only |
| 4 · Real-data audit (read-only, database copy) | Engine 3 faithfulness errors found by reviewers | 0; each one is a blocking bug |
| | Edge support, tier distribution, handoff discrepancies, false merges | Reported; any false merge is a blocking bug |

Layer 4 results are reported separately from the controlled fixture results. They record IDs, statuses, counts and reviewer labels only; raw output stays in `.local/`. Faithfulness (must be 100%) and end-to-end edge support (measured) are reported as separate numbers, because Engine 3 cannot be more accurate than Engine 2's model verifier.

## Sign-offs

Record each sign-off with name and date before merge. They do not block implementation.

- [ ] The Engine 2 owner accepts the tables and payloads in final plan §5.2 as Engine 3's read interface.
- [x] The team approves adding `networkx>=3.2,<4` to `pyproject.toml` (needed by RC-T04). Approved by the project owner on 2026-12-11.
- [ ] The Engine 4 and Engine 5 owners agree to reference `snapshot_id` and to consume `ConflictPair.kind` and `GapCheck.strength`. Note: [Engine 4's spec](../004-gap-discovery/spec.md) currently binds its own outputs to `(job_id, corpus_id)`; Engine 4 must choose which Engine 3 snapshot it reads (a pinned `snapshot_id` or `latest` by `sequence`).
- [ ] Dashboard owner reviews the `ComparisonSnapshot` shape.

## Run log

### 2026-12-11 · RC-T00 baseline (documentation only)

- **Revision:** `522cde8` plus uncommitted Engine 3 documentation changes. No source files changed.
- **Command:**
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  python -m unittest discover -s tests -v
  ```
- **Environment:** `C:\Users\User\anaconda3\python.exe`, Python 3.12.8. No project virtual environment; project dependencies are not installed.
- **Result:** `Ran 51 tests`, `FAILED (errors=17)`. No failures in tests that could run. All 17 errors are environmental:
  - 13 × `ModuleNotFoundError: No module named 'pymupdf'` (12 test modules failed to import, plus `test_gap_evidence.test_engine3_can_call_guard_on_handoff_record`);
  - 2 × `ModuleNotFoundError: No module named 'fastapi'` (`discovery.test_workflow`, `test_job_lifecycle`);
  - 2 × `ssl.SSLError` in subtests of `discovery.test_omniroute.test_worker_loads_omniroute_from_dotenv_and_respects_environment_overrides`.
- **Consequence:** because 14 modules fail to import, 51 is an undercount of the full suite. Engine 3 tests that use Engine 2's acquisition and understanding modules (RC-T01b onward) need the project dependencies installed to run.

### 2026-12-11 · Environment set up

- Created the project-local `.venv` (gitignored) from `C:\Users\User\anaconda3\python.exe` (Python 3.12.8) and ran `.venv\Scripts\python -m pip install -e ".[acquisition,rag,discovery]"`. The install succeeded. `networkx` 3.7 is installed as a transitive dependency of `torch`; `pyproject.toml` still does not list it until RC-T04 and its sign-off.

### 2026-12-11 · RC-T01a · Contracts and schema

- **Revision:** `522cde8` plus uncommitted Engine 3 changes: `src/research_gap/comparison/{__init__,contracts,repository}.py` and `tests/comparison/{__init__,builders,test_contracts,test_repository}.py`. No Engine 2 or shared files changed.
- **Engine 3 tests:**
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m unittest discover -s tests/comparison -t tests -v
  ```
  Result: `Ran 41 tests`, `OK`. The first run found 1 error in a test builder (`claim(citations=())` read `citations[0]`); the builder was fixed and the contract was unchanged.
- **Full offline suite:**
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m unittest discover -s tests -v
  ```
  Result: `Ran 173 tests`, `FAILED (errors=2, skipped=4)`; 167 passed, including all 41 Engine 3 tests. The 2 errors are the same environmental failure as the baseline: both subtests of `discovery.test_omniroute.test_worker_loads_omniroute_from_dotenv_and_respects_environment_overrides` raise `ssl.SSLError: [SSL] unknown error` from `ssl.create_default_context()` while `httpx.Client` is constructed. The Anaconda base interpreter's SSL module cannot create a context on this machine. No Engine 3 code is involved.
- **Covered:**
  - Contracts: `GraphEdge` rejects empty, unsorted or duplicate evidence and invalid polarity. A verified `ClaimRecord` rejects, one by one:
    - the older `supported` verdict;
    - a partial verdict;
    - missing clause evidence;
    - unresolved, missing or other-version citations;
    - abstract spans;
    - `possible_conflicts`;
    - missing polarity.

    On-demand claims carry no polarity. Factual cells need exactly one primary verified claim, and the cell's evidence must equal its claims' evidence. Unknown cells reject claims, evidence, values, labels and flags in all three statuses. `unreported` needs examined passages; the other unknown statuses need a reason. Rows need all six fields and must cite only their own versions. The matrix has one sorted row per study. Conflicts:
    - two studies from one study are rejected;
    - `contradiction_asserted` must be `False`;
    - opposing findings require review.

    Gap checks follow the routing rules. Only the scored version carries a `PaperHandoff`. `snapshot_id` must match its parts, and the disabled normalizer must record zero model calls.
  - Repository:
    - **Migration:** works on a fresh database (idempotent) and on a copy of an existing Engine 2 schema with data. Existing rows are untouched, only the six new tables are added, and the original file's hash is unchanged.
    - **Commit:** stores the canonical payload with its hash, with no `created_at` in the payload. A duplicate commit is a no-op with the file hash unchanged.
    - **Sequence:** increments for a new input or configuration, and `history`/`latest` order follows it.
    - **Constraints:** an unknown corpus is rejected by the foreign key. `UPDATE` and `DELETE` are blocked by triggers. The database rejects empty, invalid-JSON and wrong-polarity edge evidence.
    - **Scope:** reads and writes are scoped to session and job.
    - **Integrity:** a tampered payload is detected on read. The source issues no `UPDATE`, `DELETE`, `REPLACE` or upsert, and the schema is additive only.
- **Additions beyond the final plan:**
  - Triggers enforce snapshot immutability in the database.
  - A draft snapshot has `sequence=None`; the repository assigns the sequence inside the commit transaction.
  - The snapshot carries `labels`, which feed `comparison_aliases`.
  - `CitedSpan` applies the quote-length rule only to resolved citations, so tampered citations can still be kept as `audit_only`.
  - The edge evidence check uses `CASE`, so malformed JSON fails the constraint instead of raising an error.

### 2026-12-11 · RC-T01b step 1 · Draft evaluation datasets (not frozen)

- **Files:** `evaluation/datasets/edge-latency-comparison-v1.json`, `engine3-normalization-labels-v1.json` and `engine3-scenarios-v1.json`, all `status: draft_for_review`. Review notes and the rules R1–R12 that the expected outputs depend on are in [dataset-review.md](dataset-review.md). No code reads these files yet.
- **Contents:**
  - the acceptance fixture: 4 claims, with expected outputs for `starting-v1` and `expanded-v2`;
  - 70 label pairs: 30 equivalent (21 merge in v1, 9 known under-merges) and 40 hard negatives;
  - 22 scenarios and 9 gap-aggregation cases.
- **Consistency check:** done with a scratchpad script that is not engine code and is not in the repository. It uses Engine 2's own `claim_clauses`, `clause_issues`, `missing_metrics` and `uncovered_terms`, plus an independent reference implementation of `canonical_key`.
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python <scratchpad>\check_engine3_datasets.py evaluation\datasets
  ```
  Result: `OK: no problems found` (`pairs=70 same=30 negatives=40 scenarios=22`). On a copy with 4 planted errors (a wrong offset, a span missing from its passage, a wrong canonical key, a false merge), the checker reported all 4.
- **Limitation:** the check covers internal consistency only. Whether the label judgements and intended scenario behaviors are correct needs the project owner's review before freezing.

### 2026-12-11 · RC-T01b step 2 · Dataset review and freeze

- **Reviewer:** the authoring agent, under authority delegated by the Engine 3 owner. This is a self-review, not an independent human review. The decisions, the 12 errors fixed and the frozen hashes are in [dataset-review.md](dataset-review.md).
- **Changes from the drafts:**
  - adopted rules R1–R15, with new rules R13–R15, written into `final_plan.md` §1, §6 and §7 and the spec's amendments table;
  - added scenario `sc23`;
  - added label pairs `p31`, `p32` and `n41`–`n45`.

  The datasets now hold 23 scenarios and 77 label pairs (32 equivalent, 45 negative).
- **Checks:** the checker now also recomputes, from the inputs, every scenario's tiers, edges, support counts, unknown totals, cell evidence, primary placement and conflict contexts, and the guard-case outcomes.
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python <scratchpad>\check_engine3_datasets.py evaluation\datasets
  ```
  Result: `OK: no problems found` (`pairs=77 same=32 negatives=45 scenarios=23`). On copies with 6 planted errors, it reported all 6. 20 `canonical_key` edge cases also pass.
- **Incident, fixed:** two tool calls ran concurrently. A stale version of the planted-error script ran against `evaluation\datasets` instead of a scratch copy, and changed 4 values in two draft files:
  - `sc02-v1-s2.start`;
  - one `sc01` clause span;
  - `p31.canonical_key`;
  - `p32.normalized`.

  It also re-serialized both files without formatting. The 4 values were restored by a script that first asserted each corrupted value, and both files were re-formatted. The checker then passed, and the restored data matches the intended edits. Nothing outside those two files was touched. Planted-error tests now copy into a separate directory first.
- **Status:** all three datasets are `frozen`. Nothing is committed.

### 2026-12-11 · Commits and checkout safety

- **Commits on `feature/engine-3`:** `f7e0681` (RC-T01a code and tests), `a6794da` (frozen datasets and specs), `f016516` (`.gitattributes`). Nothing has been pushed.
- **Finding:** with `core.autocrlf=true`, a fresh Windows checkout would have rewritten the frozen datasets to CRLF and changed their hashes. `.gitattributes` now pins only the three Engine 3 dataset files to `eol=lf`.
- **Check:** the committed blobs contain no carriage returns, and their SHA-256 hashes equal the frozen hashes. A fresh `git -c core.autocrlf=true clone` also reproduces all three frozen hashes.

### 2026-12-11 · RC-T01b · Adapter, claim gate and seed

- **Revision:** `f016516` plus uncommitted Engine 3 changes:
  - `src/research_gap/comparison/{contracts,claim_gate,engine2_adapter}.py`;
  - `tests/comparison/{seed,test_contracts,test_claim_gate,test_engine2_adapter}.py`.

  No Engine 2 or shared file changed (`git status`).
- **Engine 3 tests:**
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m unittest discover -s tests/comparison -t tests -v
  ```
  Result: `Ran 83 tests`, `OK`.
- **Full offline suite:**
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m unittest discover -s tests -v
  ```
  Result: `Ran 215 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the same environmental `ssl.SSLError` in `discovery.test_omniroute` as the baseline. Every other test passed, including all Engine 3 tests.
- **Frozen-scenario acceptance:** all 14 `engine2_seed` scenarios are written through Engine 2's own write paths:
  - the discovery journal;
  - `AcquisitionRepository.commit`;
  - `PassageIndex.index`, with only the chunker replaced;
  - `StrategyStore` profiles, slices, plans and screening.

  The real adapter reads them back. They give exactly the frozen tiers and tier reasons, and the frozen handoff discrepancies (`sc07`: `datasets` `citation_missing_record`, `methods` `citation_unresolved`). The first run already matched. The seed maps version IDs to `openalex:<id>` and index labels to `ChunkConfig` keys ([dataset-review.md](dataset-review.md#seeding-conventions-found-in-rc-t01b-no-dataset-change)).
- **Covered:**
  - **Gate:** each quality code alone (`unverified`) and each integrity code alone (`audit_only`). Combined failures list every code, sorted, and integrity wins. A resolution result must be consistent with its citation's resolved flag. On-demand covers verified, unverified, unresolved, wrong key and wrong version. R2 challenge and its four non-challenge cases are covered.
  - **R11 discrepancies:** recorded when only the gate rejects. Not recorded when both sides agree, when Engine 2 skips a mismatched profile, or for a non-scored version.
  - **Adapter:**
    - slice and index-passage citations resolve, including an abstract index passage;
    - a one-character shift is `citation_unresolved` and a missing record is `missing_record`;
    - a wrong index key and a profile identity mismatch go to `audit_only` (profile states are dropped, with a diagnostic);
    - an unknown corpus raises, and a corpus document without a source raises;
    - membership follows the requested snapshot (an earlier snapshot excludes a later document);
    - a shortlisted study outside the corpus is a diagnostic;
    - a version mismatch gives two `VersionInput`s, and Engine 2's handoff values for `sc01` and `sc04` come through;
    - screening observation IDs and states come through, and ambiguous matches pass through;
    - title fallback uses `paper_version`;
    - the input digest is stable across loads and across a separate process (`PYTHONHASHSEED=random`), and changes with the index key and with a new on-demand result.
  - **No writes:**
    - row counts and the file hash are unchanged;
    - the adapter also succeeds through a read-only (`mode=ro`) SQLite connection, which rejects any write statement, including a no-op `INSERT OR IGNORE`;
    - the test proves the connection rejects `summary()`.
- **Fault injection** (in-memory `mock.patch`; no file edited): every planted fault made tests fail:
  - `resolve_hit` always true: 3;
  - legacy verdict accepted: 5;
  - `possible_conflicts` ignored: 3;
  - integrity codes treated as quality: 10;
  - adapter calls `summary()`: 1;
  - screening spans never resolve: 2.
- **Contract changes:**
  - R12, R2 and R15 relaxations;
  - `CitedSpan.kind="missing_record"`, which is never resolved;
  - `VersionInput` keeps `screening_*` apart from the profile's `field_states`/`extractions`, each restricted to its role;
  - `HandoffDiscrepancy.reasons` is a sorted tuple.

  These are recorded in [final_plan.md](final_plan.md) §5.3 and §6.
- **Remaining limitations:**
  - The seed cannot store partial parsing (it needs a coverage representation) or several acquired versions per study. Those scenarios (`sc02`, `sc03`, `sc10`) use the direct loader, which arrives with the evaluation harness.
  - The adapter has not yet been run on a real completed Engine 2 database. That is the real-data audit (§9.2, step 4).

### 2026-12-11 · RC-T02 · Normalizer

- **Revision:** `534462e` (RC-T01b, committed) plus uncommitted Engine 3 changes:
  - `src/research_gap/comparison/{aliases,normalizer}.py` (new);
  - `tests/comparison/test_normalizer.py` (new);
  - `tests/comparison/{seed,test_claim_gate}.py`.

  No Engine 2 or shared file changed.
- **Engine 3 tests:** same command as RC-T01b. Result: `Ran 120 tests`, `OK`.
- **Full offline suite:** same command as RC-T01b. Result: `Ran 252 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the baseline `ssl.SSLError` in `discovery.test_omniroute`; every other test passed.
- **Merge gate (RC-T02):**
  - Merge precision on `engine3-normalization-labels-v1` is **1.000**: 23 merges, all labeled `same`.
  - All 45 hard negatives stay distinct.
  - Recall is 0.71875 (23/32), exactly as frozen. The 9 known under-merges (p22–p30) are listed in the dataset. Recall on alias-covered pairs is 1.000.
  - For all 77 pairs, `canonical_key` and the normalized value equal the frozen `canonical_key` and `normalized` columns.
- **Guard cases:**
  - All 7 dataset guard cases give their expected outcome.
  - **Finding:** g05 (one alias claimed by two canonicals) is also rejected by the numeric guard, because `rpi board` has no digit, so it does not isolate the duplicate-alias rule. A dedicated digit-free test was added. Fault injection showed that without it, removing the duplicate-alias check went undetected. The frozen dataset is unchanged.
- **Scenario check:** anchored labels were computed for all 23 scenarios: the 14 `engine2_seed` scenarios through the real seed and adapter, and the 9 others gated directly from clean citations by `seed.direct_strategy_claims`.
  - Every expected entity edge target has an anchored label on its claim.
  - All 3 expected conflict contexts (`sc15`, `sc16`, `sc21`) equal the intersection of the two claims' labels (R3).
  - Only `sc22`'s qualifier is rejected (`not_in_cited_span`).
  - `sc21` maps `Raspberry Pi 4B` through `condition-raspberry-pi-4`, and ResNet-50 and ResNet-101 stay distinct.
  - `sc23`'s subject-only method gives no label (R1 recall miss).
  - Non-verified claims give no labels.
  - The direct gate also reproduces the frozen tiers of the 9 direct-only scenarios, including `sc02`, `sc03` and `sc10`.
- **Fault injection** (in-memory code swaps; no file edited). Every planted fault made tests fail; the number is how many:

  | Planted fault | Failing tests |
  |---|---|
  | Numeric guard disabled | 5 |
  | Plain-substring anchoring | 14 |
  | Aliases cross dimensions | 5 |
  | Stemming | 2 |
  | Sign dropped | 7 |
  | Superscripts fused by NFKC | 1 |
  | Left boundary ignored | 5 |
  | Right boundary ignored | 9 |
  | Proposals unchecked or `DisabledNormalizer` called | 4 |
  | Unverified claims anchored | 5 |
  | Span outside its citation accepted | 2 |
  | Alias chain allowed | 1 |
  | Alias claimed twice | 1 |
  | Non-canonical entries allowed | 1 |
- **Plan amendments**, all stricter, with no dataset expectation changed (final plan §7.2):
  - superscript and subscript digits are separated before NFKC;
  - there is no `numeric_override` in v1;
  - extra loader rejections;
  - whole-phrase anchoring inside a resolved citation;
  - the list of proposal rejection reasons.
- **Remaining limitations:**
  - Whole-phrase anchoring misses hyphenated suffixes (`ResNet-50-based`), a recall cost.
  - Whitespace-separated continuations are still accepted. For example, `ResNet 50` anchors inside `ResNet 50 v1.5`. Engine 2's claim check is the only defence there.
  - The 9 known under-merges stay unmerged until alias entries with labeled pairs are added.
  - `direct_strategy_claims` handles only clean citations; tampered and unstored citations and on-demand results in direct scenarios wait for the RC-T07 loader.

### 2026-12-11 · RC-T03 · Matrix

- **Revision:** `64157e0` (RC-T02, committed) plus uncommitted Engine 3 changes:
  - `src/research_gap/comparison/matrix.py` (new);
  - `src/research_gap/comparison/contracts.py` (`MatrixRow.ambiguous_with`);
  - `tests/comparison/direct.py` and `tests/comparison/test_matrix.py` (new).

  No Engine 2 or shared file changed.
- **Engine 3 tests:** same command as RC-T01b. Result: `Ran 156 tests`, `OK` (36 of them in `test_matrix.py`).
- **Full offline suite:** same command as RC-T01b. Result: `Ran 288 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the baseline `ssl.SSLError` in `discovery.test_omniroute` (both subtests of `test_worker_loads_omniroute_from_dotenv_and_respects_environment_overrides`); every other test passed.
- **Merge gate (RC-T03), golden matrix exact:**
  - `edge-latency-comparison-v1`, `starting-v1` and `expanded-v2`: every cell of every row equals the frozen expectation, including statuses, claims, primary and `duplicate_of`, evidence, reasons, `version_states` and titles. Both unknown summaries match exactly: 1/9 and 1/14 for unreported/insufficient, with 1 version not handoff-validated (`benchmark-v1`).
  - `benchmark` v1/v2: the v2 claim is primary and the v1 claim is `duplicate_of` it, each keeping its own evidence.
  - `engine3-scenarios-v1`: all 23 scenarios match through every loader they list, 29 scenario–loader runs in all. The 14 `engine2_seed` scenarios go through the real seed and adapter; the direct ones go through `tests/comparison/direct.py`. Every unknown summary matches.
  - The 6 scenarios with both loaders give identical matrices once Engine 2's `openalex:` version prefix is mapped back.
  - Covered through the scenarios: scored/acquired folding (`sc01`), the two analyzed versions (`sc02`), `cross_version_tension` (`sc03`), metadata-only, failed and partial parse (`sc10`), abstract-only `unreported` (`sc11`), screening-only rows 6–8 (`sc12`), the challenged negative (`sc09`), on-demand results (`sc08`) and ambiguous rows (`sc20`).
- **Unit tests:** one per status-mapping row (1–9) plus the order between them; profile over screening over unanalyzed text over nothing, with `version_states`; primary order (published first, Engine 2's choice, lowest ID); duplicates by canonical key only across versions; tension only across versions; R2 over version preference; audit IDs and observations on every cell; the display version; the version-kind mapping pinned to `acquisition/service.py:203-204`; labels only from verified claims; determinism under shuffled input; and unknown summary counts.
- **Fault injection** (in-memory source swaps; no file edited). Every planted fault made tests fail; the number is how many:

  | Planted fault | Failing tests |
  |---|---|
  | Primary ignores published-first | 8 |
  | Duplicates ignore the value | 1 |
  | Duplicates compare raw text | 1 |
  | Tension disabled | 4 |
  | Challenger not forced primary (R2) | 1 |
  | Screening outranks profile | 5 |
  | `unreported` lost | 8 |
  | Row 4 before row 2 | 1 |
  | Display version always scored | 3 |
  | Scored versions counted as not handoff-validated | 25 |
  | Audit IDs dropped | 12 |
  | Observations dropped | 3 |
- **Plan amendments** (final plan §7.3, gap-filling; no dataset expectation changed): ranking unknown sources, primary order, R2 over version preference, tension, the row 3 guard, row 9 reasons, "has text", whole `FieldEvidence` on cells, labels on cells, `MatrixRow.ambiguous_with`, and unknown summary definitions.
- **Remaining limitations:**
  - Row order is applied literally, so a metadata-only version that still has a profile reports the profile's `insufficient_evidence`, not `unavailable`. Both are unknown, and neither produces a fact.
  - A failed parse without a profile is `unavailable` even if the document has an abstract. `VersionInput` does not record abstract presence.
  - Open: the `sc22` diagnostic name (see [dataset-review.md](dataset-review.md#found-in-rc-t03-no-dataset-change)) is reconciled when snapshot diagnostics are built.

### 2026-12-11 · RC-T04 setup · `networkx`

- Commit `f224e52` holds RC-T03.
- The owner asked for `networkx>=3.2,<4` to be added to `[project].dependencies` in `pyproject.toml`. It is a shared-file change.
- Reinstalled with `.venv\Scripts\python -m pip install -e ".[acquisition,rag,discovery]"`. `import networkx` reports 3.7.
- The team sign-off for the dependency (§1) is still to be recorded before merge.

### 2026-12-11 · RC-T04 · Graph and counts

- **Revision:** `f224e52` (RC-T03, committed) plus uncommitted changes:
  - `src/research_gap/comparison/graph.py` (new);
  - `tests/comparison/test_graph.py` (new);
  - `pyproject.toml`, which adds `networkx` (shared file, changed at the owner's request);
  - `normalizer.py` and `test_normalizer.py`, which rename the diagnostic to `unanchored_label:`.

  No Engine 2 file changed.
- **Engine 3 tests:** same command as RC-T01b. Result: `Ran 181 tests`, `OK` (25 of them in `test_graph.py`).
- **Full offline suite:** same command as RC-T01b. Result: `Ran 313 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the baseline `ssl.SSLError` in `discovery.test_omniroute` (both subtests); every other test passed.
- **Merge gate (RC-T04), golden edges and counts exact:**
  - `edge-latency-comparison-v1`: in both corpora, the edge set (relation, source, target, claim, polarity, version, evidence), the node list and the support counts equal the frozen expectations. `latency` lists `benchmark` once although two versions give two edges. `expanded-v2` gives supported `[counterexample]` and explicit-negative `[benchmark]`.
  - `engine3-scenarios-v1`: all 23 scenarios through every listed loader (29 runs) give the exact edge sets and support counts, and every `diagnostics_include` entry is present: `shortlisted_outside_corpus:outside` and `unanchored_label:sc22-methods:method`. Where listed (`sc21`–`sc23`), label sets are exact. `sc23`'s subject-only method stays a recall miss. No input produced a graph diagnostic.
  - The NetworkX `MultiDiGraph` holds exactly the node table and the edge table, keyed by `edge_id`, with identical attributes.
- **Unit tests:** only verified claims give edges; a rejected edge is logged and its siblings survive; each edge's evidence is every resolved citation of its claim; explicit-negative entity edges only in their own field; condition labels are never nodes; on-demand and challenged claims give claim edges only; relation by field; two versions count once; R13; `problem` and `combination` counts; ambiguous studies count separately; and the query helpers `studies_with`, `neighbors_of`, `co_occurrence` and `subgraph_for`.
- **Fault injection** (in-memory source swaps). Every planted fault made tests fail; the number is how many:

  | Planted fault | Failing tests |
  |---|---|
  | Unverified claims give edges | 8 |
  | Edge gate skips the unresolved check | 1 |
  | Field-match rule off | 10 |
  | On-demand results give entity edges | 1 |
  | Challenged negatives give entity edges | 3 |
  | Condition labels become nodes | 20 |
  | R13 off | 4 |
  | A rejected edge aborts the build | 1 |
  | Edge evidence from the first citation only | 1 |
  | `problem` counts include on-demand results | 1 |
  | Entity polarity forced to `supported` | 16 |
  | `co_occurrence` counts versions, not studies | 1 |

  The first fault-injection run found three gaps, all fixed by new tests:
  - On-demand results never carry labels in the fixtures, and the edge contract hid the fault.
  - No claim had two citations.
  - My first co-occurrence mutant had no effect.
- **Plan amendments** (final plan §7.2 and §7.4): the `unanchored_label:` name and the prefix rule for `diagnostics_include`, how `edge_id` is built, the edge gate and its diagnostic, the node set, the `problem` and `combination` count rules, and the query helpers.
- **Remaining limitations:**
  - No frozen record exercises a `combination` count.
  - `EvidenceGraph` is built on demand from the tables and is not stored.
  - The team sign-off for `networkx` is still open.

### 2026-12-11 · RC-T05 · Conflicts

- **Revision:** `ae15659` (RC-T04, committed) plus uncommitted Engine 3 changes: `src/research_gap/comparison/conflicts.py` and `tests/comparison/test_conflicts.py` (both new). No Engine 2 or shared file changed.
- **Engine 3 tests:** same command as RC-T01b. Result: `Ran 203 tests`, `OK` (22 of them in `test_conflicts.py`).
- **Full offline suite:** same command as RC-T01b. Result: `Ran 335 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the baseline `ssl.SSLError` in `discovery.test_omniroute` (both subtests); every other test passed.
- **Merge gate (RC-T05), golden conflicts exact:**
  - `starting-v1` gives 0 pairs.
  - `expanded-v2` gives exactly one `coverage_contrast`: `benchmark-v2-metrics-latency` (evidence `reported-limitation`) against `followup-v1-metrics-latency` (evidence `known-counterexample`), with context `[condition:raspberry pi 4, metric:latency]`, `context_complete=true`, `requires_review=false` and `contradiction_asserted=false`. The `benchmark-v1` duplicate forms no second pair.
  - All 23 scenarios through every listed loader (29 runs) give exactly the frozen pairs: `sc15` (incomplete context), `sc16` (`finding_polarity_opposition`, requires review) and `sc21` (pairing through the alias), and none elsewhere.
  - The `sc18` known recall miss ("median inference latency" against "latency") stays unpaired.
- **Unit tests:**
  - **Pairing rules:** the condition rule; the dataset rule (different benchmarks give no pair); `context_complete`; the negative field's own dimension; `limitations` sharing any entity but never a condition alone; findings needing a shared metric plus a shared stated condition and dataset.
  - **Sides and output:** no pair within one study even across versions; duplicates represented by their primary; unverified, challenged and on-demand claims are never sides, even when labels are supplied for them; ambiguous pairs flagged for review; context is the intersection of label sets; pairs deduplicated, sorted and stable under input order.
- **Fault injection** (in-memory source swaps). The number is how many tests failed:

  | Planted fault | Failing tests |
  |---|---|
  | Pairs within one study | 3 |
  | Duplicates form pairs | 2 |
  | Challenged negatives are sides | 1 |
  | Unverified claims are sides | 1 |
  | Condition rule off | 4 |
  | Dataset rule off (coverage) | 3 |
  | Any shared dimension for every field | 1 |
  | Findings need no shared metric | 1 |
  | Findings condition rule off | 1 |
  | Findings do not require review | 3 |
  | `context_complete` ignores datasets | 1 |
  | Ambiguous pairs not flagged | 1 |
  | Sides swapped | 7 |
  | Context is the union of labels | 1 |
  | On-demand results are sides | 0, an equivalent mutant: `ClaimRecord` forbids polarity on on-demand results, and a side needs one |

  The first run found 3 gaps, each closed by a new test:
  - unverified claims became sides when the detector was handed their labels;
  - the context used the union of labels instead of their intersection;
  - one test passed without testing anything, because it had no eligible positive side.
- **Plan amendments** (final plan §7.5): side eligibility, the field of the positive side, context as an intersection, the `limitations` dimension, `context_complete` for findings, review for ambiguous matches, and the `reason` templates.
- **Remaining limitations:**
  - No quantitative contradiction detection.
  - No broader/narrower aliases, so `sc18` stays a known miss.
  - No frozen record has a `limitations` negative or an ambiguous-match pair; both are covered by unit tests only.

### 2026-12-11 · RC-T06 · Engine, gap checks, invariants, replay, CLI

- **Revision:** `ef35092` (RC-T05, committed) plus uncommitted Engine 3 changes:
  - new: `src/research_gap/comparison/{gaps,invariants,engine,__main__}.py`, `tests/comparison/{test_gaps,test_invariants,test_comparison}.py`;
  - changed: `comparison/contracts.py` (`CellClaim.challenged`, `ComparisonSnapshot.handoffs`, sorted unique `diagnostics`), `comparison/matrix.py` (sets `challenged` on the claim), `comparison/claim_gate.py` (`GATE_REVISION`), `tests/comparison/{builders,seed,test_contracts}.py` (`seed.add_on_demand_result`).

  No Engine 2 or shared file changed (`git status`).
- **Engine 3 tests:** same command as RC-T01b. Result: `Ran 241 tests`, `OK` (12 in `test_gaps.py`, 11 in `test_invariants.py`, 15 in `test_comparison.py`).
- **Full offline suite:** same command as RC-T01b. Result: `Ran 373 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the baseline `ssl.SSLError` in `discovery.test_omniroute` (both subtests); every other test passed.
- **Merge gate (RC-T06), all tests pass; golden gap checks exact:**
  - All 14 frozen `gap_checks` (sc01, sc02, sc04, sc07, sc08, sc09) match strength, validator and reason through their loaders, including R14 (`sc07`: a field with a handoff discrepancy is rejected although Engine 2 alone gives `verified_basis`) and R15 (`sc01`: Engine 3's own checks before `not_handoff_validated`).
  - All 9 frozen `gap_aggregation_cases` (ga01–ga09) match.
  - Every valid frozen input (both edge-latency corpora and all 29 scenario–loader runs, 31 inputs) assembles with zero invariant violations.
- **Build, replay and storage tests** (`test_comparison.py`, on seeded Engine 2 databases):
  - A build commits exactly the assembled snapshot (sequence 1, one row per study, 0 attempts rows).
  - Replay returns the stored snapshot, and the database file hash is unchanged; all 14 Engine 2-shaped scenarios build and replay this way.
  - A new on-demand result on the same corpus (`sc08`, added after the first build as a later Engine 2 `evidence` run would) changes `input_digest` and gives sequence 2 with the new finding; the sequence 1 snapshot is unchanged.
  - An alias-table change gives a new `config_digest` and sequence 2; the old snapshot is unchanged.
  - A failure injected mid-commit (after the snapshot and row inserts) leaves every comparison table empty, and a retry then commits sequence 1.
  - An invariant violation, either reported or produced by a corrupted graph builder (a dropped support count, caught as INV-05), aborts before any write.
  - A held worker slot raises `WorkerBusy` and nothing is written. An unknown corpus is rejected. Only the disabled normalizer is accepted.
- **CLI acceptance** through the normal entry point, on a scratch copy of the `sc13` seeded database whose index key is the real v3-lock key (the CLI itself unmodified):
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m research_gap.comparison list-corpora @scope
  .venv\Scripts\python -m research_gap.comparison show @scope --corpus-id $corpus
  .venv\Scripts\python -m research_gap.comparison build @scope --corpus-id $corpus   # twice
  .venv\Scripts\python -m research_gap.comparison show @scope --corpus-id $corpus
  .venv\Scripts\python -m research_gap.comparison build @scope
  ```
  Results: `list-corpora` listed both corpora (exit 0). `show` before any build exited 1 with `snapshot_not_found` and created no tables. The first `build` committed sequence 1 (2 rows, 4 edges, 0 conflicts, 10 `insufficient_evidence` cells, `model_calls` 0); the second reported `replayed: true` with the same `snapshot_id`, and the database hash was unchanged. `show` returned the stored snapshot with its 2 handoffs. `build` without `--corpus-id` exited 2. The same commands are covered by `CliTests`, which also checks that the read commands leave the database hash unchanged.
- **Fault injection** (in-memory source swaps; tests `test_gaps`, `test_invariants`, `test_comparison`, `test_contracts`). The number is how many tests failed:

  | Module | Planted fault | Failing tests |
  |---|---|---|
  | `gaps` | Discrepancy check off | 4 |
  | | Universal absence allowed off the handoff path | 4 |
  | | No-claim-in-version check off | 3 |
  | | Challenged negative accepted for scoped absence | 1 |
  | | Scoped-absence check off | 4 |
  | | Claims not filtered by version | 1 |
  | | Handoff matched by study only | 5 |
  | | Acquired/scored reasons swapped | 5 |
  | | Versions counted as studies | 2 |
  | | Weak contributors ignored | 2 |
  | | All-rejected reported as tentative | 2 |
  | | Discrepancy matched by study only | 0, an equivalent mutant: Engine 2 gives one handoff per study (its scored version), and discrepancies exist only for a handoff |
  | `invariants` | Each of INV-01 (evidence), INV-02 (corpus; version), INV-03 (duplicates), INV-04, INV-05, INV-06, INV-07, INV-08, INV-09, INV-10 switched off | 2 each |
  | | INV-05 negatives not net of supported | 6 |
  | | `validate` never raises | 12 |
  | `engine` | `validate` not called | 2 |
  | | Replay off | 2 |
  | | Worker slot off | 2 |
  | | Alias table left out of `config_digest` | 2 |
  | | Handoffs not stored | 12 |
  | | Handoff discrepancies dropped | 5 |
  | | Input diagnostics dropped | 1 |
  | | Replay reported as new | 2 |
  | | Normalizer guard off | 2 |

  33 of 34 caught. The first run found 2 gaps, each closed by a new test: claims from another version satisfied a gap check (now `sc02` quantnet-v2), and a challenged negative supported scoped absence off the handoff path (now `sc09` with its handoff removed).
- **Plan amendments** (final plan §6, §7.6, §7.7): stored handoffs so gap checks read the snapshot only; `CellClaim.challenged`; `scored_version_has_no_paper_handoff`; `config_digest` includes every rule revision; `validate` takes the alias table; replay status from `ComparisonEngine.run`; read commands never create tables.
- **Remaining limitations:**
  - The edge-latency corpora exist only as direct inputs, not as an Engine 2 database, so they are assembled and validated but not committed; commits are tested on the 14 seeded scenarios.
  - The CLI acceptance run used a seeded database, not a real Engine 1/2 job. The real-data audit (RC-T07) needs OmniRoute set up and a completed job; neither exists yet.

### 2026-12-11 · RC-T07 · Evaluation harness (layers 1–3)

- **Revision:** `7aa5232` (RC-T06, committed) plus uncommitted RC-T07 files: new `src/research_gap/comparison_evaluation.py`, `tests/comparison/test_evaluation.py`, `evaluation/results/engine3-fixture-evaluation.json`. No Engine 2 or shared file changed. The harness, tests and first results were committed as `ecabcbc`. The committed results file was then regenerated on a clean tree at `ecabcbc` (`working_tree_clean: true`, all gates passed) and committed separately.
- **Harness command** (the normal entry point):
  ```powershell
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m research_gap.comparison_evaluation --suite fixtures --output evaluation/results/engine3-fixture-evaluation.json
  ```
  Result: exit 0, `"passed": true`, `"failed_gates": []`, 17 of 17 gates passed, runtime 18.8 s. `config_digest` `530236a20f87…`; dataset SHA-256s `ef785f50d319…` (edge-latency-comparison-v1), `5a8335ac32fb…` (engine3-scenarios-v1), `fce9accc4139…` (engine3-normalization-labels-v1).
- **What it scores:** 31 inputs (both edge-latency corpora, the 17 direct scenario runs and the 14 Engine 2-seeded runs read back by the real adapter). It expands the expected outputs from the dataset conventions with its own code, not the unit tests' comparators, so it is a second, independent reading of the frozen expectations.
- **Layer 1 (faithfulness):**
  - INV-01 to INV-10: 0 violations on 31 inputs. The harness assembles with the built-in gate disabled and counts violations itself, so a violation is reported rather than raised.
  - Replay determinism: identical `payload_sha256` for all 31 inputs across two builds in the parent process (random hash seed) and one build in each of two subprocesses (`PYTHONHASHSEED` 1 and 2). Seeded inputs are built on byte-identical copies of the same database, and the in-process replay wrote nothing.
  - Snapshot immutability, 9 checks, all true:
    - edge-latency follows its dataset's `replay_and_evolution` statements: each corpus gets sequence 1; `starting-v1` is unchanged after `expanded-v2`; replay returns the stored snapshot with zero writes; an alias-table change gives sequence 2 and leaves sequence 1 unchanged. The direct input was given a scratch job's scope and committed through the real `ComparisonRepository`, which closes the RC-T06 limitation that edge-latency was never committed;
    - an `UPDATE` is refused ("immutable");
    - through the full engine: the `sc13` one-document corpus is unchanged after the corpus grows; a later `sc08` on-demand result gives sequence 2 and the first snapshot is unchanged.
  - Commit round trip: for all 14 seeded inputs, the committed snapshot reads back equal to the assembled one, apart from `sequence`.
- **Layer 2 (golden accuracy), all exact:**
  - matrix status accuracy 1.000 and full-cell exact accuracy 1.000 over 264 cells;
  - edges 87/87, precision 1.000, recall 1.000;
  - nodes, support counts and conflicts exact;
  - gap checks 14/14 and gap aggregation 9/9 (ga01–ga09);
  - unknown summaries, claim tiers (48 verified, 9 unverified, 3 audit-only), handoff discrepancies, complete label lists and `diagnostics_include` all exact.
- **Layer 3 (component accuracy):**
  - Normalization, 77 labelled pairs: 23 merges, 0 false merges, precision 1.000. Recall is 0.719 overall and 1.000 on the 3 alias-covered pairs. The 9 known under-merges (p22–p30) are listed, every pair matches its `v1_expected`, and all 7 guard cases behave as labelled.
  - Entity anchoring, the 6 inputs with complete label lists: 28/28, precision 1.000, recall 1.000. Every emitted label in all 31 inputs also passes an independent literal whole-phrase check against its anchor quote. Known miss listed: `sc23` MobileNetV2, a subject-only method (R1).
  - Conflicts: 4 emitted, 4 expected, precision 1.000. Recall is 1.000 against the v1 expectations and 0.8 against ground truth (5 pairs). The one miss is listed: `sc18` "median inference latency" vs "latency", the recorded v1 limit.
  - Status mapping: the expected-to-emitted confusion matrix is diagonal only (207 `insufficient_evidence`, 29 `supported`, 12 `explicit_negative`, 12 `unavailable`, 4 `unreported`). The breakdown by Engine 2 source state is in the results file.
- **Harness tests** (`test_evaluation.py`, 23 tests):
  - Metrics match hand computation on small cases: precision 2/3 and recall 1/2 on `{a,b,c}` vs `{b,c,d,e}`; on edge-latency `expanded-v2`, 18 of 18 cells, swapping one expected edge gives exactly (n−1)/n precision and recall, and one changed expected status gives 17/18 with a single off-diagonal entry.
  - Planted defects lower the right metric: a missing conflict, a dropped support count (reported as INV-05), an extra label, a false normalization merge, and a wrong aggregation rule.
  - The whole suite passes every gate through its CLI, and the committed results equal a fresh run on every stable field.
  - Existing output is never overwritten.
  - The real-data audit runs on a backup copy and leaves the source byte-identical with no comparison tables; it lists every edge with its evidence for review; it refuses output outside `.local/`; it rejects a scope that does not match the database.
- **Engine defects caught by the harness** (scratch script, each defect applied to the module source in memory and every case rebuilt and scored): 10 of 10 caught.
  - 6 failed a harness gate: cross-version tension inverted, row 9 reason changed, `context_complete` loosened, conflict anchor polarity inverted, explicit-negative edge field rule inverted, one verified study establishing a gap.
  - 4 were stopped earlier by contract validators before scoring: `unreported` mapped to insufficient without a reason, polarity opposition not flagged for review, condition labels made into entity edges, and the legacy `supported` verdict accepted.
  - After the source was restored, no gate failed.
- **Engine 3 tests:** `Ran 264 tests`, `OK`.
- **Full offline suite:** `Ran 396 tests`, `FAILED (errors=2, skipped=4)`. The 2 errors are the same two `discovery.test_omniroute` subtests that failed in the RC-T06 baseline (`ssl.SSLError`). This run happened after OmniRoute and its key were set up; their error text was not re-inspected in this run.
- **Layer 4 (real-data audit): not run.**
  - OmniRoute 3.8.55 is now installed (npm, Node 22.24.0), the ChatGPT plan is connected, `OMNIROUTE_API_KEY` is set, and `/v1/models` lists `chatgpt/gpt-6-luna`. `RG_OMNIROUTE_MODELS` and `RG_ENGINE2_SETTINGS` both name only that route.
  - No live Engine 1/2 job has been run yet, so no completed database exists to audit.
  - The key itself can list all 488 gateway models. The code enforces the single Luna route, but restricting the key in the dashboard is recommended.
  - The audit command is ready:
    ```powershell
    .venv\Scripts\python -m research_gap.comparison_evaluation --suite real-audit --database .local/jobs.sqlite --session-id <S> --job-id <J> --corpus-id <C> --output .local/engine3-real-audit.json
    ```
    It builds on a backup copy, so the source database is never written.

### 2026-12-11 · Decision G · Abstract tier (decision-first DF-T3)

- **Decision.** The owner approved decision G on 2026-12-11. See the [decision-first specification](../platform/decision-first/spec.md).
- **Code.**
  - New `abstract_stated` cells and abstract edges.
  - INV-11.
  - Revisions `matrix-v2`, `graph-v2`, `comparison-v2` and harness `engine3-evaluation-v2`.
- **Dataset.** Acceptance moves to the frozen `engine3-scenarios-v2`, with `sc12` re-derived and `sc24-abstract-tier` added; `-v1` is unchanged.
- **Results.**
  - 268 Engine 3 tests pass.
  - The fixture evaluation passes all 17 gates on 32 cases.
  - Details are in the [decision-first run log](../platform/decision-first/verification.md#2026-12-11--df-t3--engine-3-abstract-tier-offline).

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
python -m research_gap.comparison_evaluation --suite fixtures --output evaluation/results/engine3-fixture-evaluation.json
```

## Record before merging

- [ ] Tested commit, commands, and pass/fail counts recorded in the run log.
- [x] Migration verified on a fresh database and on a copy of an existing Engine 2 database (RC-T01a run log).
- [x] Adapter no-write test passes (RC-V07): row counts and file hash unchanged, and the adapter also runs through a read-only connection (2026-12-11 run log).
- [x] Layers 1–3 meet every merge gate (RC-T07 run log; `evaluation/results/engine3-fixture-evaluation.json`, 17 of 17 gates).
- [ ] Real-data audit recorded with zero Engine 3 faithfulness errors, or its absence recorded as a limitation.
- [ ] All sign-offs above recorded.
- [ ] Independent human review of the frozen datasets' label judgements and scenario intent recorded, or its absence recorded as a limitation (the 2026-12-11 freeze was a self-review by the authoring agent).
- [ ] Limitations recorded:
  - v1 does not detect quantitative contradictions;
  - there are no broader/narrower aliases, so phrasing such as "median inference latency" versus "latency" misses conflicts;
  - Engine 2 analyzes one version per study per job, so dual-version analysis is tested only with synthetic fixtures;
  - live corpus advancement through Engine 5 is unverified;
  - acquired-version evidence is not handoff-validated;
  - Engine 3 accuracy is bounded by Engine 2's model verifier.

### 2026-12-11 · Live-data fixes in the Engine 2 adapter and matrix

- **`ambiguous_with` was empty on live data.**
  - Engine 1 records ambiguous matches as version-ID pairs; the adapter compared them with study IDs. The test seed used study IDs, which hid the bug.
  - The new `ambiguous_partners` maps both forms to shortlisted study IDs, and drops pairs whose partner is not on the shortlist or that fall inside one study.
- **Studies outside the decision-first screening subset.** They now have screening status `not_selected` and reason `not_selected_for_screening`, instead of `screening_not_run`. Frozen scenario expectations are unchanged, because no frozen scenario has an unscreened study.
- **Tests.** `tests/comparison/test_abstract_tier.py::LiveDataRegressionTests`. Engine 3: 270 tests pass. Fixture evaluation: all 17 gates pass on 32 cases.

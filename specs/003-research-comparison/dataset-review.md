# Engine 3 — evaluation dataset review (RC-T01b, step 1)

**Status:** **Frozen on 2026-12-11.** Any change to a record or an expected output now requires a new dataset ID.

**Reviewer:** Claude, the agent that wrote the drafts, reviewing under authority the Engine 3 owner delegated ("do not ask me to approve technical decisions that you can responsibly evaluate yourself"). This is a self-review, **not an independent human review**. To make up for that, the review checked every expectation that depends on Engine 2 against Engine 2's source code, and a separate checker recomputed the derived outputs (see [Checks](#checks)). An independent human review of the label judgements (`same`) and of scenario intent is still recommended before merge, and is listed in [verification.md](verification.md).

| Dataset | Contents | SHA-256 (LF content) |
| --- | --- | --- |
| [edge-latency-comparison-v1.json](../../evaluation/datasets/edge-latency-comparison-v1.json) | The acceptance fixture derived from `edge-latency-v1` (which stays unchanged), with 4 claims and expected outputs for `starting-v1` and `expanded-v2` | `ef785f50d319a8cdc9d9d8d622b344e3c421d1b176d2ef45e3b593af936ed9bb` |
| [engine3-normalization-labels-v1.json](../../evaluation/datasets/engine3-normalization-labels-v1.json) | 77 pairs: 32 equivalent (23 merge in v1, 9 known under-merges) and 45 hard negatives. Also one alias entry and 7 alias-loader guard cases. | `fce9accc4139583638ff6595e7850ed330c0c257de1e5e5d4c332253247e7086` |
| [engine3-scenarios-v1.json](../../evaluation/datasets/engine3-scenarios-v1.json) | 23 scenarios with full expected outputs, plus 9 gap-aggregation cases | `5a8335ac32fbba31380fb2d4384312b2f08d0e7a0d4e03cf717f86e5d5f46d36` |

The hashes are taken over the files as written (LF line endings). With `core.autocrlf=true`, a Windows checkout may contain CRLF, so tests should hash LF-normalized content.

## Decisions

Every rule below is **adopted**. Each is written into [final_plan.md](final_plan.md) §6–§7, and the spec's amendments table points here.

| ID | Rule | Decision and reason |
| --- | --- | --- |
| **R1** | Entity labels come only from qualifiers named `method`, `dataset`, `metric` or `condition`, never from a claim's `subject`. | **Adopted; amends decision C.** A subject has no declared dimension. In the acceptance fixture, subjects such as "The benchmark" would otherwise become false `metric` nodes. The cost is a recall miss when a method is named only as a subject; `sc23` records it. A false entity is worse than a missed one. |
| **R2** | A challenged negative is never primary. It gives a claim edge only, with no entity edge, count or conflict side, and the cell is `supported` with `challenged=True`. | **Adopted, and stricter than the draft.** The draft headlined `sc09` as `explicit_negative`, even though a verified passage in the same paper reports the measurement (3.2 J). Engine 2 also promotes the field and drops that negative (`field_profiles.py:156-162`), so this keeps Engine 3 consistent with gap routing. |
| **R3** | Conflict pairs use primaries only; side `a` is the negative; the context is the intersection of the two claims' anchored labels. | **Adopted.** Without it, two versions of one study produce duplicate pairs. |
| **R4** | `canonical_key`: keep minus signs, exponents and comparison symbols; keep leading-decimal numbers as written; `% + # ± ~` are always tokens. | **Adopted, and widened during review.** The draft's key would falsely merge `−20 °C`/`20 °C`, `1e-5`/`1e5` and `batch size < 8`/`batch size 8`. Pairs `n41`–`n43` now guard against this, and `n44`–`n45` add near-misses to the Raspberry Pi alias entry. |
| R5 | Cell order, `audit_claim_ids`, observations, `version_states`, and `field_state`/`evidence_level` only for status rows 3–4. | Adopted; needed for exact comparison. |
| R6 | Fixed reasons for status rows 2, 6, 7 and 9; otherwise Engine 2's reason is passed through. | Adopted. The draft invented a screening reason (`abstract_truncated`); Engine 2 actually emits `invalid_abstract_quote`, and `sc12` now uses that. |
| R7 | `tier_reasons` lists **every** failed gate check, sorted. | **Adopted, and corrected.** The draft listed one reason per claim, which left it unclear which reason to report. |
| R8 | `unknown_summary` definitions. | Adopted. |
| R9 | `aggregate_gap_support`: `established` needs ≥2 studies at `verified_basis` and no contributor that is rejected, tentative or not handoff-validated; `insufficient` when no contributor is non-rejected; otherwise `tentative`. | Adopted. A rejected contributor blocks `established` (`ga06`). |
| R10 | `not_handoff_validated_versions` counts non-scored versions that contribute ≥1 verified claim. | Adopted. |
| R11 | A handoff discrepancy is recorded when Engine 2 counts `(field, value)` as verified but the gate does not. | Adopted. It also corrects the readiness report: Engine 2's filter checks the verdict, clause support, `possible_conflicts` and citation identity, but not whether a citation still resolves. |
| R12 | Synthetic fixtures may have several `acquired` versions per study, and still at most one `scored`. | Adopted; the `StudyInput` contract is relaxed in RC-T01b. |
| **R13** | A study with a `supported` edge for a key is not listed in that key's `explicit_negative_studies`. | **New.** A negative is scoped by its claim's context ("not on a Jetson Nano"). Counting it next to positive evidence would tell Engine 4 the study did not measure the metric. Both edges stay; `sc23` tests it. |
| **R14** | A gap check on a scored-version field with a handoff discrepancy is `rejected` (`handoff_discrepancy:<field>`). | **New; closes a false-positive path.** In `sc07`, Engine 2 alone would return `verified_basis` for a field that rests on a tampered or missing citation. |
| **R15** | A request on a non-scored version is checked by Engine 3 first: universal absence, then fields without a verified claim, then scoped absence without an unchallenged negative are rejected. Only a request that passes all three gets `not_handoff_validated`. | **New; fixes a hole in §7.6.** Before, any such request, even a universal-absence claim or one about a field with no evidence, came back `not_handoff_validated` and could feed a tentative lead. `sc01` tests all four outcomes. |

## Errors found and fixed during review

1. `sc09` headlined a challenged negative (R2).
2. `sc07` left a false-positive gap path through Engine 2's handoff (R14).
3. Plan §7.6 could not reject requests on acquired versions (R15).
4. `canonical_key` had three false-merge risks (R4).
5. Tier reasons were ambiguous (R7).
6. `sc12` used a screening reason Engine 2 never emits (R6).
7. Guard case `g06` would have been rejected by the numeric guard (`rpi model` ← `rpi 4`), so it did not test dimension scoping as intended. Found by the strengthened checker and fixed.
8. `sc21` listed only some of its labels; the list is now complete.
9. The `sc11` unreported cell omitted `field_state` and `evidence_level`.
10. The `sc08` factual cell carried `examined_passage_ids` that the status mapping does not record.
11. The acceptance fixture's profile fields did not name their verified claim or verdict, which an Engine 2 seed needs.
12. The scenario conventions did not define how `gap_checks`, `labels`, `version_states` or `original_values` are compared.

Coverage added: `sc23`, for scoped negatives next to positive evidence (R13) and for subject-only methods (R1).

## Checks

The checker is a script in the session scratchpad; it is not engine code and is not in the repository.
- **Against Engine 2:** every quote equals its document text at its offsets. Every strategy C and verified on-demand claim passes Engine 2's own `claim_clauses`, `clause_issues`, `missing_metrics` and `uncovered_terms`. Every screening span matches its abstract.
- **Independent recomputation:** for every scenario, the checker recomputes the following from the inputs alone and compares them with the hand-written expectations:
  - tiers and tier reasons (§7.1);
  - claim and entity edges (§7.4, R1, R2), including anchoring;
  - support counts (R13);
  - unknown totals;
  - cell evidence unions, primary placement and status;
  - conflict sides and contexts.
- **Labels:** an independent reference implementation of `canonical_key` agrees with every hand-written key and alias normalization, and with 20 additional edge cases. No negative pair merges, and every guard case's expected outcome follows from the guard rules.
- **Result:** no problems found. On copies with 6 planted errors (a wrong offset, an entity edge from a negative finding, an R13 violation, a promoted legacy verdict, a wrong unknown total, a dropped minus sign), the checker reported all 6.
- **What it cannot check:** whether `same` judgements, scenario intent and gap-check expectations reflect good research judgement. The Engine 2 behavior they encode was read from `field_profiles.py`, `contracts.py`, `preliminary.py` and `provenance.py`, and the seeded scenarios will re-verify it against the running code in RC-T01b.

## Known limitations recorded with the freeze

- `FLOPs` and `FLOPS` differ only in case, so v1 merges them. The pair is left out of the label set because papers use the two interchangeably and the ground truth is ambiguous.
- Broader/narrower terms are never merged ("median inference latency" vs "latency"; `sc18`).
- R1 loses entities that Engine 2 recorded only as subjects (`sc23`).
- Explicit-negative counts carry no context of their own; consumers read it from the claim (R13).

## Follow-on work in RC-T01b code (done 2026-12-11)

- Relax `StudyInput` to allow several `acquired` versions (R12). **Done.**
- Allow `challenged=True` on a `supported` cell whose non-primary claim is the challenged negative (R2). **Done**; a challenged cell must be `supported` and keep a non-primary explicit negative.
- Allow `GapCheck(strength="rejected", validator=None)` for non-scored versions (R15). **Done**; `verified_basis` and `tentative` still require `validator="paper_handoff"`.
- `seed.py` must write each profile field's `Extraction.value` equal to its claim's value, because Engine 2 matches on `(field, value)`. **Done.**

## Seeding conventions found in RC-T01b (no dataset change)

Seeding the scenarios through Engine 2's write paths showed that two kinds of dataset identifier cannot be stored verbatim. Both are handled by mechanical, one-to-one mappings in `tests/comparison/seed.py`. The frozen files and their hashes are unchanged, and every expected value is compared after the same mapping.

| Dataset value | Stored as | Why |
|---|---|---|
| Version ID `v` (for example `energy-v1`) | `openalex:v` (`seed.engine2_version`) | Engine 2 derives a version ID from its discovery record as `<source>:<work_id>` (`discovery/contracts.py`, `Record.version_id`), so no Engine 2 database can hold `energy-v1`. |
| Index key label (`pinned-key`, `other-key`) | `ChunkConfig(embedding_identity="engine3-seed:<label>").key` (`seed.index_key`) | An index configuration key is a hash of a `ChunkConfig` (`rag/contracts.py`). |

Study, document, claim, request and passage IDs are stored verbatim. With these mappings, all 14 Engine 2-shaped scenarios give exactly the frozen tiers, tier reasons and handoff discrepancies (see the [run log](verification.md#run-log)). This re-verifies, against the running Engine 2 code, the Engine 2 behavior the expected outputs encode.

## Found in RC-T02 (no dataset change)

- The normalizer reproduces every frozen `canonical_key` and `normalized` value for all 77 pairs and all 7 guard-case outcomes. The R4 definition needed no correction.
- Guard case `g05` (one alias claimed by two canonicals) is confounded: `rpi 4` → `rpi board` also fails the numeric guard, so `g05` alone cannot detect a missing duplicate-alias check. `test_normalizer.py` adds a digit-free case that isolates the rule. A future labels dataset should make `g05` digit-free.
- The implementation is stricter than the frozen R4 text in one place. Superscript and subscript digits are separated before NFKC, so `10³` never becomes `103`. No pair in the dataset contains such characters, so no expected output changes.

## Found in RC-T03 (no dataset change)

- Every frozen matrix expectation reproduces exactly: both `edge-latency-comparison-v1` corpora, and all 23 scenarios through every loader each one lists. Where both loaders apply, they give the same matrix.
- Scenario row expectations omit `original_values` on factual cells. The test derives them by the dataset's own `original_values` convention (claim values in claim order), not from engine output.
- `sc20` expects `ambiguous_with` on rows, which the RC-T01a `MatrixRow` contract lacked. The field was added to Engine 3's contract; the dataset is unchanged.
- **Resolved in RC-T04:** `sc22` lists the diagnostic `unanchored_label:sc22-methods:method`, but plan §7.2 (RC-T02) and the normalizer wrote `label_unanchored:sc22-methods:method:not_in_cited_span`. The frozen dataset wins: the normalizer now writes `unanchored_label:<claim>:<dimension>:<reason>`. A `diagnostics_include` entry matches a diagnostic exactly or as a `:`-delimited prefix, so the reason is kept.

## Found in RC-T04 (no dataset change)

- Every frozen edge list, node list (edge-latency), support count, listed label set (`sc21`–`sc23`) and `diagnostics_include` entry reproduces exactly, through every loader. No graph diagnostic appears in any frozen input.
- No frozen record yields a `problem` + method + dataset combination, so `combination` counts are covered only by unit tests.

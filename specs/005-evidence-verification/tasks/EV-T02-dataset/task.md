# EV-T02 · Frozen dataset `engine5-critic-v1`

**Depends on:** EV-T01 · **Requirements:** EV-01 to EV-08 (acceptance data) · **Status:** Done (2026-12-12)

## Goal

Write a small synthetic dataset, with its expected outcomes, **before** the reconciler and workflow code exist. Later tasks then test against fixed answers, not against whatever the code produces. `edge-latency-v1` stays unchanged and is still used for its own trace (one gap: `uncertain` on `starting-v1`, then `reject` on `expanded-v2`).

## Contents of `evaluation/datasets/engine5-critic-v1.json`

| Part | What it holds |
| --- | --- |
| `meta` | `id`, `status: frozen`, freeze date, `purpose`, `synthetic: true`, a `change_policy` saying any edit needs a new ID, and the reviewer (an AI self-review, stated as such; not an independent human review) |
| `session` | Idea, `date_from`, `language: en` |
| `shortlist` | 6 discovery studies as `RankedStudy`-shaped records (title, abstract, authors, DOI or arXiv ID, open PDF locations) |
| `starting` | The Engine 3 direct-input spec for the starting corpus `c0`, in the format of `tests/comparison/direct.py` / `edge-latency-comparison-v1` |
| `candidates` | A `GapDiscoveryResult` with 5 first revisions G1 to G5, each with `GapMetadata`, on `c0` |
| `pool` | Frozen provider pages, keyed by `(source, query terms)` or by a terms pattern. They contain new studies N1 to N14 plus copies of shortlisted studies under other provider IDs |
| `pool_documents` | For each new study, its abstract, and for some a one-page full text. Also the Engine 3 claims and observations it adds when ingested |
| `scenarios` | Named runs, each with its own scripted critic replies, provider failures and expected results (see below) |

## Scenarios and expected results

| Scenario | Setup | Expected (written before the code) |
| --- | --- | --- |
| `S1-four-outcomes` | G1 to G5, all providers up, 2 rounds | G1 `reject` in round 1 (N1's full-text claim contradicts it; verified tier; stops search). G2 `retain` (2 distinct studies support it; complete counter search; stops). G3 `refine` in round 1 → G3′ rechecked in round 2 → `retain` (abstract tier). G4 `uncertain` (only abstract hints; budget ends). G5 `reject` through the cross-candidate route: N1, found by **G1's** query, also contradicts G5 |
| `S2-early-stop` | As S1 | Round 2 issues **no** query for G1, G2 or G5 |
| `S3-dedupe` | The pool repeats 3 shortlisted studies under other IDs (CORE copy, OpenAlex DOI, arXiv preprint) and 1 study with the same title but other authors | 3 `existing_hits` (no slots). 1 `ambiguous_hit` counted as new. No study is merged |
| `S4-caps` | The pool offers 30 new studies across the queries | Round 1 admits 10 and round 2 admits 10. `attempted_studies` = 25 + 20 = 45. A third round is never opened |
| `S5-outage` | All 3 providers fail in both rounds; the critic proposes `retain` for G2 | G2 is downgraded to `uncertain` (`retain_without_counter_search`). No `retain` anywhere. Coverage is `failed` for each source and round |
| `S6-refine-late` | G3 is refined only in round 2 | G3′ ends `uncertain` (`refined_without_recheck`). It does not inherit G3's decision |
| `S7-bad-critic` | The critic cites an unknown alias, puts one alias on both sides, and cites an abstract alias for a reject that it claims is verified | The items are rejected per EV-05, the revisions affected become `uncertain`, and the tier is recomputed (it is never taken from the model) |

Each scenario's expected block states: the final outcome and tier per gap, the decisive evidence (by study and exact quote), `stops_search`, queries per round per gap, `new_studies_attempted` per round, `existing_hits`, `corpus_id` changes (count, not hash), and the reason codes.

## Files

- New: `evaluation/datasets/engine5-critic-v1.json`
- Edit: `evaluation/datasets/README.md` (one section that describes the dataset and its change policy)
- New: `tests/verification/test_dataset.py` (structure checks only)
- New: `tests/verification/fixtures.py`, which loads the dataset into a seeded job. It uses `tests/comparison/seed.py` and `direct.py` where possible.

## Rules for the data

- Every quote is an exact substring of its document at the stated page or abstract offsets. The loader validates this, as `FrozenExample` does.
- No real paper, author or DOI. Use the reserved test DOI prefix `10.5555/` and arXiv-like IDs that cannot exist (for example `2999.00001`).
- An expected outcome must follow from the EV-G and EV-H rules applied to the scripted replies. Where a guard overrides the model (S5, S7), the expected outcome is the guard's.
- After freezing, the file only changes under a new ID (`engine5-critic-v2`).

## Out of scope

Running Engine 5 on the dataset. That is EV-T08 to EV-T10.

## Done when

- [x] The dataset and the README section exist, and the dataset is frozen with a date.
- [x] `test_dataset.py` passes.
- [x] The dataset review is recorded in `evaluation.md`.

**As built.** The offsets were computed by a one-off builder script that is not committed, so that re-running it cannot overwrite the frozen file. The JSON is the source of truth. The rule "expected `reason_codes` must be present, others may be added" was added to `meta.conventions` during the review.

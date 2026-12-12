# EV-T13 · Gap validity, adjudication consistency, replay versioning and study labels

**Depends on:** EV-T12 · **Requirements:** EV-O (amended, owner approved 2026-12-12), EV-H rule 6 (refine), EV-M (ledger), EV-N (replay), EV-C (unchanged) · **Status:** Implemented and verified offline (2026-12-12); controlled live validation awaits separate owner approval.

## Why

The EV-T12 audits found three problems that the owner approved fixing in one bounded task (2026-12-12):

- **P-2.** The adjudicator checks that the quotes support the claim, not that the claim is a gap. In validation set 2, 3 of 15 adjudications upheld a claim that restates a reported finding (4a `fbd0` r1, 4b `d980` r1 and r2). One of them (`d980`) ended as a final retain.
- **O-T12-1.** The same claim and the same quote were judged `confirmed` in one round and `contradicted` in the next.
- **O-T12-3.** The critic's refinements wrote brief-local study labels ("S10", "S12") into new claims and questions. The label maps were not stored, so the text cannot be linked to a study.

Any fix that changes the adjudicator prompt or schema also changes its call keys. A recorded run that is resumed would then send new calls and mix two rule sets. The replay safeguard below is therefore part of the same task.

EV-T13 is the last planned Engine 5 correction before controlled live validation, merge review and handover.

## Scope

**In scope:**
1. P-2: gap form in the existing adjudication call.
2. The consistency rule.
3. Versioned rules with historical replay.
4. The study-label rule and label maps.
5. The frozen dataset `engine5-adjudication-v2`.
6. Tracked audit tools for handover.

**Out of scope (owner, 2026-12-12):**
- P-1 (full-text check questions) and P-3 (full isolation by a second call).
- Any change to Engine 4.
- Shared contracts (`src/research_gap/contracts.py`), `jobs/`, `pyproject.toml`, the SQLite schema.
- Budget increases.
- Changes to recorded live runs.
- Milestone 8.
- Live calls, push, merge or a pull request.

## 1. Gap form (P-2, rule EV-O amended)

The adjudication call stays one batched call per critic call. Each item reply now assesses two separate properties:

1. **Support:** whether the cited evidence supports the claim. These are the existing fields `quotes[]`, `gap_status`, `strength`, `extraction_error` and `note_stance`.
2. **Gap validity:** whether the claim describes a research gap at all. These are two new fields, `gap_form` and `stated_absence`.

### New reply fields (adjudicator v3, `AdjudicationItemReplyV3`, strict)

The fields come in this order: `number`, `quotes`, **`gap_form`**, **`stated_absence`**, `gap_status`, `strength`, `extraction_error`, `note_stance`, `reason`. The instruction asks for the gap form from the claim and the quotes **before** the reviewer note is read.

| Field | Values | Meaning (as told to the model) |
| --- | --- | --- |
| `gap_form` | `stated_limitation` | The claim names a limitation, weakness, open issue or future work, and a quote has the authors state it, even when it is phrased as a result |
| | `missing_evaluation` | The claim says a specific evaluation, measurement or comparison was not done |
| | `conflict` | The claim says studies disagree, and the quotes report incompatible results on the same question |
| | `reported_finding` | The quotes report a result, and the claim restates it without naming anything missing, limited or contested. A research question asking for more work does not change this |
| | `unclear` | The quotes do not show which form the claim has (unclear or insufficient evidence) |
| `stated_absence` | bool | True only if a quote explicitly says that what the claim names was not done, not reported or not addressed. Silence, an unknown field or a missing quote is never absence |

### Verdict rules for a `retain` (in addition to the EV-T12 rules, which are unchanged)

| Rule | Code when it fails |
| --- | --- |
| `gap_form` is not `reported_finding` | `not_a_gap_statement` |
| `gap_form` is not `unclear` | `gap_form_unclear` |
| A `missing_evaluation` needs `stated_absence` | `absence_not_stated` |
| A `conflict` needs direct, same-scope **supporting** quotes from at least 2 distinct studies (`study_id`, the Engine 3 study identity, so two versions of one study count once) | `conflict_not_shown` |

A retain that fails any rule is `uncertain`, with `adjudication_failed` plus the codes. It is **never** `reject`. The failure is closed, as in EV-T12.

**What is kept:**
- **Tiers.** An upheld retain still gets `verified` or `provisional` retention from its evidence tier. A `stated_limitation` form never raises a provisional retain to verified.
- **Claim text.** The adjudicator never rewrites a claim, so an author-reported limitation keeps its wording and qualifiers.
- **Engine 4's `basis_kind`.** It is not read: it was `author_reported_limitation` in both restated-finding cases.
- **Reject rules.** They are unchanged. `gap_form` and `stated_absence` are recorded for a reject but not used, so the EV-T12 reject rules apply exactly as before. The consistency rule below applies to both outcomes.

**Not built here (owner option in proposals.md):** an upheld "not a gap" reject.

### Isolation (L-T12-1 / P-3, unchanged in kind)

- The gap form is asked first, from the claim and quotes only, and the reply schema puts it before `note_stance`.
- One call still reads the reviewer note after the evidence, so this is **partial isolation, not independent blind adjudication**. It needs no extra call.
- The adjudicator still never sees the proposed outcome, the side of a quote, or the critic's tier, stop flag and codes.

## 2. Adjudication consistency

**Evidence identity (`evidence_key`).** This is the stable key of:
- the revision ID, which also covers the claim, rationale and question wording;
- the sorted, de-duplicated list of quotes as shown, each as `(study_id, field, evidence_tier, location, source_study, quote text as sent, quote_truncated)`.

**What changes the key and what does not:**

| Change | Same key? | Why |
| --- | --- | --- |
| Reordered quotes | yes | The list is sorted |
| A duplicated quote | yes | The list is de-duplicated |
| The side a quote was cited for | yes | The adjudicator never sees it |
| New evidence | no | The quote set changes |
| Other text, or a different cut | no | The quote text as shown changes |
| Another tier or location | no | A shown field changes |
| A new revision (changed claim, rationale or question) | no | The revision ID changes |

**Verdict signature.** This is `(gap_status, strength, gap_form class)`. The gap form class is either **gap**, meaning `stated_limitation`, `missing_evaluation` or `conflict`, or **not a gap**, meaning `reported_finding` or `unclear`.

**Rule.** It applies under `ev-t13`, to rejects and retains alike. Before the verdict rules, each item with a reply is compared with every earlier adjudication of this run that has the same `evidence_key` and a reply.
- If any earlier record has a different verdict signature, the decision fails closed as `uncertain` with `adjudication_failed` and `adjudication_inconsistent`.
- The new record names the earlier one in `inconsistent_with` (for example `r1:reassess`).
- The earlier record and its decision are never changed: both stay in their round entries with their reasons.
- An identical signature is not an inconsistency.

## 3. Versioned rules and historical replay

### Rule sets

| Rule set | Adjudicator prompt and schema | Retain rules | Consistency | Study-label rule and label maps |
| --- | --- | --- | --- | --- |
| `ev-t12` | v2: `INSTRUCTION_V2`, `AdjudicationReply` (the EV-T12 code at `bf5be4a`/`42bf3b2`, byte for byte) | EV-T12 | no | no |
| `ev-t13` | v3: `INSTRUCTION_V3`, `AdjudicationReplyV3` | EV-T12 + gap form | yes | yes |

The set-1 prompt (v1) was replaced before EV-T12 was committed. It is not kept: set-1 runs are complete, so they replay from their stored results.

### Pinning a run

The ledger entry `@verification` / `rules` = `{"version": …}` is written once, first write wins, after the stored-result check and before round 1 opens:
- **A fresh run** pins the current rule set (`ev-t13`).
- **A run with Engine 5 round entries but no `rules` entry** was started before EV-T13. It is pinned `ev-t12` and continues under the EV-T12 prompt, schema and rules. Its call keys are then exactly the recorded ones, so settled calls replay.
- **An explicit `rules=` argument** to `run_verification` (Python only; the CLI has none) is used for a fresh run. If it differs from the stored pin, the run raises `ValueError` and nothing is mixed.
- `VerificationResult.rules` records the pin. It is `None` in results stored before EV-T13.

### Replay rules

1. **A completed run** returns its stored `result:` entry with zero calls, whatever its rules (unchanged, EV-N). Nothing is written.
2. **A stored round entry is never adjudicated again.** If `round:<r>:plan` or `round:<r>:reassess` already exists, the workflow skips adjudication for that stage, and the reconciler applies the stored decisions. Before EV-T13 the workflow re-adjudicated and relied on the call replaying. With a new prompt, that would have dispatched new calls.
3. **An adjudication call that settled before a crash** replays under the pinned rule set, with the same key, so it makes zero calls. Normal call identity (`structured_call` operation keys) is never bypassed.
4. **Stored records are never re-evaluated.** EV-T13 rules are applied only to fresh adjudications in `ev-t13` runs. Older `Adjudication` records load with the new fields at their defaults (`rules`, `gap_form`, `stated_absence`, `evidence_key` and `inconsistent_with` all `None`), which means "not assessed; recorded under EV-T12 or earlier". They are not compared by the consistency rule.

5. **The critic calls of a stored stage are rebuilt as recorded (D-T13-1).**
   - **Finding.** When a run stopped after `round:<r>:reassess` was stored but before `round:<r>:outcome`, the resumed round rebuilt its plan and reassessment calls from the revisions active *after* the stored entries had been applied. The payload then differed from the recorded call, so the call did not replay: a new critic call was dispatched and charged, and its answer was ignored, because the stored entry wins.
   - **Who is affected.** The defect predates EV-T13, and T13-13 found it. Completed runs are not affected (rule 1).
   - **Fix.** For a stage whose entry is stored, the workflow passes the revisions that the entry's decisions name, in their recorded order, which is the order the call was sent in. The call key is therefore the recorded one, so the call replays with zero calls.
   - **Unchanged.** Normal call identity is not bypassed.

`REVISION = "verification-v1"` (the strategy configuration) does not change. Changing it would make every recorded job fail with "resume with the same strategy configuration".

## 4. Internal study labels (O-T12-3)

### Namespaces (documented for the dashboard)

| Label | Where it appears | Meaning | Resolved through |
| --- | --- | --- | --- |
| `S<n>` in Engine 4 text (starting revisions, the `@gaps` result) | rationale | An Engine 4 **signal** | `GapDiscoveryResult.signals[].signal_id` → its basis studies and evidence |
| `S<n>` in Engine 5 critic text | rationale, reason, and (before EV-T13) claim or question | A **study** numbered per critic call | That call's label map: `studies` |
| `E<n>` in Engine 5 critic text | rationale, reason | An **evidence alias**, per call | That call's label map: `evidence` |
| `S<n>`, `Q<n>` in adjudicator text | adjudication `reason` | A study or quote, numbered **per item** of one adjudicator call | That call's label map: `items[number]` |

### Rule (EV-H rule 6, refine, `ev-t13` only)

A refined claim or research question is `invalid_refinement`, plus `internal_label`, when it contains a token `S<n>` or `E<n>` that both:
- is a label of that critic call (a study label or evidence alias the model was shown); and
- does not occur as a whole word in the literature the call showed: the idea, titles, values and quotes.

This is the existing fail-closed path, so the refinement becomes `uncertain`. Nothing is rewritten, and no study identity is guessed.

The literature exemption keeps scientific terms such as "S1 subunit" or "E1 enzyme" valid when the corpus uses them. Lower-case tokens, and labels that the call did not show, are never flagged. Rationales and reasons may keep labels, which the maps make resolvable.

### Label maps

Each critic and adjudicator call's map is stored in the round's reconciler entry, next to `proposed` and `adjudications`, as `labels` (`ev-t13` only). It names the call by `document` and `operation`, which are the `structured_call` key of the call record.

| Call | The map holds |
| --- | --- |
| Critic | `revisions` (item number → revision ID); `studies` (`S<n>` → study ID and the version IDs shown); `evidence` (`E<n>` → study ID, version ID and evidence IDs) |
| Adjudicator | `revisions` (item number → revision ID); `items` (item number → its `S<n>` → study, and its `Q<n>` → study, version IDs and evidence IDs) |

- `RoundOutcome.labels` carries the round's maps into `VerificationResult`, which is what the dashboard reads.
- The maps are rebuilt by the reconciler from the ledger, so they survive restart and replay unchanged.
- `verification/labels.py` resolves a text's labels against a map. Engine 4 signal IDs are resolved separately.
- Runs before EV-T13 have no maps. The resolver reports every label there as `unresolved` (`no_label_map`) and never reconstructs one.

## 5. Frozen dataset `engine5-adjudication-v2`

The file is `evaluation/datasets/engine5-adjudication-v2.json`. `engine5-adjudication-v1` and every other dataset stay unchanged.

### Historical items (33)

The 33 items are every adjudicated decision of the two EV-T12 live sets: 17 from set 1, plus the EV-T11 probe reject (adjudicated in the EV-T12 probe check), and 15 from set 2.

Each item has:
- **Provenance:** run folder, gap, revision, round, stage and code version.
- **The adjudicator's view:** claim, rationale, question, quotes as sent (≤ 1,500 characters each, with study, field, tier, location and the source flag), and the reviewer note.
- **The proposed outcome and tier.**
- **Model-generated records, kept apart:** the in-run adjudication; for set 1, also the two v2 re-adjudication passes.
- **Manual labels, kept apart:** supported or not, the gap form, the expected EV-T13 decision, and a note. These were assigned by the AI reviewer on 2026-12-12, not by the owner.

**Coverage:**
- all 4 known reported-finding false accepts: the 3 of set 2 named above, plus set 1's 4a `fbd0` r1, the same claim upheld in the earlier set;
- the 9 legitimate final retains of set 2;
- the unsupported rejects;
- explicit limitations;
- absence (missing-evaluation) claims;
- insufficient evidence.

No historical conflict item exists, so conflicts are covered by constructed fixtures.

### Constructed fixtures

These are separate entries, marked `origin: constructed`:
- conflict with 2 studies, and with 2 versions of one study;
- inconsistent and consistent re-adjudication;
- reordered and duplicated quotes;
- new evidence;
- a changed revision;
- label rewrites with and without a literature term;
- a legacy round entry without the new fields.

### Use and freeze

- **Use:** a development and regression set, not an independent held-out evaluation. Results on it are not unbiased production accuracy.
- **Freeze:** a SHA-256 checked by a test. Any change needs a new ID.

## 6. Handover reproducibility

`python -m research_gap.verification.audit` is tracked, offline and read-only, and has three commands and one function:
- **`refinalize RUN_DIR OUT`:** the D-T12-1 check. It re-runs only `Reconciler.finalize` on a temp copy, with the stored `final` hidden and all writes kept in memory.
- **`replay-check RUN_DIR OUT`:** proves a completed run replays with zero calls. It uses a model that fails on any dispatch, runs on a temp copy, and compares the call rows and plan rows before and after.
- **`historical OUT RUN_DIR...`:** runs both checks over many runs.
  - `refinalize` is run only for runs recorded with the adjudicator.
  - It records the SHA-256 of every original before and after the pass, plus a summary.
  - This command produced the committed results file.
- **`dataset_items(set, RUN_DIR)`** (a function, not a command): rebuilds the historical items of `engine5-adjudication-v2` and checks each rebuilt quote list against the recorded one. The manual labels were added by hand on top.

**Tests.** Tests run `refinalize` and `replay-check` on the offline harness job, so the procedure is covered without the private run folders.

**Results.** The sanitised results are committed as `evaluation/results/engine5-ev-t13-historical-checks.json`. It holds codes, outcomes, counts, gap IDs and hashes; no paper text, idea or quote.
- **Coverage.** Both checks ran on the 12 saved EV-T12 runs. `replay-check` also ran on the 7 EV-T11 runs.
- **Reproduction.** The command (needs the saved runs in `.local/`; no model call, no network):

  ```
  python -m research_gap.verification.audit historical evaluation/results/engine5-ev-t13-historical-checks.json .local/live-ev-2a-2026-12-12 … .local/live-ev12v2-5b-2026-12-12
  ```
- **Comparison with `.local/dt121-refinalize-2026-12-12/`.** The refinalize output matches that untracked check on every gap: stored and recomputed codes, outcome, retention and the other-fields flag.
- **Storage.** The raw run folders stay in the ignored `.local/`.

## Files

- **New:**
  - `src/research_gap/verification/labels.py` and `src/research_gap/verification/audit.py`;
  - `tests/verification/test_gap_validity.py`;
  - `evaluation/datasets/engine5-adjudication-v2.json`;
  - `evaluation/results/engine5-ev-t13-historical-checks.json`.
- **Edit:**
  - `verification/contracts.py`: the v3 reply, optional fields on `Adjudication`, `RoundOutcome.labels` and `VerificationResult.rules`.
  - `adjudicator.py`: rule sets, v3 and consistency.
  - `critic.py`: the label rule and maps.
  - `reconciler.py`: storing and loading the label maps.
  - `workflow.py`: the pin, the stored-round skip, and the recorded revisions for a stored stage's critic calls (D-T13-1).
  - `tests/verification/fakes.py`: the v3 answers.
  - The EV-T12 tests' helper: pins `ev-t12` explicitly, with the assertions unchanged.
  - The specs and the dataset README.
- **Not touched:**
  - the shared `contracts.py`, `jobs/`, `pyproject.toml` and the SQLite schema;
  - Engine 4;
  - `VerificationLimits` defaults and the workflow reserves;
  - the critic prompts (their call keys stay the same);
  - every recorded run.

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full offline suite.
- [x] Historical replay is checked on the saved runs with zero calls. The D-T12-1 re-finalization is reproducible from tracked code.
- [x] The dataset is frozen with provenance, and the AI-assigned labels are marked as such.
- [ ] Controlled live validation (two passes), after separate owner approval.
- [ ] Nothing is pushed or merged before the owner reviews the results.

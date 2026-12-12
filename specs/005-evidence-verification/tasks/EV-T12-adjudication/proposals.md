# EV-T12 · Proposals awaiting owner approval (P-2 and study labels)

**Status (2026-12-12):** the owner approved both proposals, with amendments, and they are implemented in [EV-T13](../EV-T13-gap-validity/task.md). This file is kept as the investigation record. The owner asked for these two write-ups before any change. Evidence: the saved live runs `.local/live-ev-*`, `.local/live-ev12-*` and `.local/live-ev12v2-*` (read only).

## P-2 · Reported findings retained as gaps

### Why a supported finding passes as a gap

Two of the 12 gaps in validation set 2 (4a `fbd0`, 4b `d980`) went through the same chain:

1. **Extraction.** A result sentence from an abstract was stored under the `limitations` field:
   - "The classifier performance dropped compared to binary classification; however, the prediction can be improved with simple ensemble techniques for some services."
   - "… synthetic subgraphs have limited benefits on non-graph models, while offering complementary gains for graph-based models in a model-dependent manner."

   Both sentences report a result that has a negative or hedged clause.
2. **Engine 4.** The sentence became an `author_reported_limitation` signal (`basis_kind`). The candidate claim restates the signal, and the actual open problem appears only in the research question ("how much does an ensemble improve…", "which combinations produce consistent gains…"). Engine 4's support check asks whether the signal supports the claim, which it does.
3. **Engine 5 critic.** In 4a the critic's refinement added a second reported finding to the claim.
4. **EV-O.** The adjudicator asks whether the evidence confirms the claim. The claim is a true description of the study, so the answer is `confirmed` / `entails`. No step asks whether the claim states something missing, limited or contested.

### Can the existing adjudication call make the distinction?

Yes, without any extra call. Each item reply would gain one enum field, `gap_form`, judged from the claim and the quotes before the reviewer's note is read:

| `gap_form` | Meaning | Examples from the live runs |
| --- | --- | --- |
| `stated_limitation` | A quote has the authors stating a limitation, an unaddressed issue or future work, and the claim names it | 2a/2b PaperQA correctness assumption; 4a/4b edge direction and temporal GNN; 4b label propagation; 5b clients/stragglers and external validation |
| `missing_evaluation` | The claim names a specific evaluation that was not done, and a quote says it was not done or is future work. An abstract's silence does not count (unchanged quote rule) | — (none upheld in set 2) |
| `conflict` | Quotes from at least 2 studies report incompatible results on the same question | — |
| `reported_finding` | The quotes report a result, and the claim restates it without naming anything missing, limited or contested | 4a `fbd0`, 4b `d980` |

The cost is about 10 output tokens per item. The call count and budget do not change.

### Proposed rules (an EV-O change)

- A `retain` is upheld only if `gap_form` is not `reported_finding`. Otherwise it fails closed to `uncertain` with a new code, `not_a_gap_statement`. It never becomes `reject`.
- `conflict` also needs `direct` quotes from at least 2 distinct studies. This is checked deterministically against the quote list; otherwise the code is `conflict_not_shown`.
- `reject` is unchanged: it still needs `contradicted`, `entails`, a direct same-scope quote and, if source-only, `extraction_error`.
  - Owner option, not recommended now: let a source-only reject stand as an extraction correction when `gap_form` is `reported_finding`. Keeping such gaps `uncertain` is the safer default, because the open question may still be valid.
- Engine 4's `basis_kind` is **not** used as a cross-check. It was `author_reported_limitation` in both bad cases, so trusting it would not help.

### Engine 4, Engine 5 or both

- **Engine 5 now (recommended).** It is the last gate before output, and it also catches restatements introduced by critic refinements (4a). It changes no shared contract and no frozen Engine 2–4 dataset.
- **Engine 4 later (separate proposal).**
  - Require synthesised claims to name the missing, limited or contested element.
  - Add a `reported_finding` verdict to its support check.
  - Fix the field assignment of result sentences upstream.

  This is the root cause, but changing it reopens the DF-T9 validation and Engine 4's frozen datasets, so it should be its own task.

### Avoiding downgrades of legitimate gaps

- Only `reported_finding` fails. The instruction will say that a quote presenting something as a limitation, weakness, open issue or future work is `stated_limitation`, even if it is phrased as a result.
- In set 2, all 9 supported final retains are `stated_limitation` by the manual audit. They are the main no-regression fixtures.
- Borderline wording ("performance dropped" given as a weakness) is labelled in the fixture set by the owner or reviewer, not decided by the rule.

### Inconsistent verdicts on identical claims and evidence

- **Deterministic consistency rule (no calls).** Each adjudication of a (revision ID, quote set) pair is already stored. If the same revision is adjudicated again with the identical quote set and its `gap_status` or `gap_form` differs from the stored one, the later decision fails closed with `adjudication_inconsistent`. Both records are kept for audit. In 4a `fbd0` this would also have ended `uncertain`, for an explicit reason.
- **Not proposed:** reusing the earlier assessment instead of asking again. It would save tokens, but the reviewer's note changes between rounds, and the note rule needs the current note.
- The route's sampling temperature is not relied on.

### Regression fixtures and acceptance checks

- **New frozen dataset `engine5-adjudication-v2`** (v1 stays unchanged): the 15 set-2 items and the 18 set-1 items, each with its claim, quotes, the note, and the manual labels (supported or not, plus `gap_form`).
- **Offline tests (unittest):**
  - one verdict per `gap_form`;
  - `reported_finding` gives `uncertain`, never `reject`;
  - `conflict` with 1 study fails;
  - the consistency rule;
  - the strict schema;
  - payload blindness unchanged;
  - stored adjudications without `gap_form` still load;
  - S1 end to end with the same call count (+2) and zero-call replay;
  - the full suite.
- **Controlled live re-adjudication** of the v2 dataset, 2 passes (needs approval):
  - the 3 restated-finding items are not upheld in either pass;
  - 0 supported decisions fail closed;
  - verdicts are identical across passes for all items.
  - Then, optionally, six full live runs.

### What it changes in approved material

- **Engine 5 module contracts** (`verification/contracts.py`): `AdjudicationItemReply.gap_form`, and `Adjudication.gap_form` (default `None`, so stored records load). The shared `contracts.py` is **not** changed.
- **The approved adjudicator prompt** (`INSTRUCTION`): the `gap_form` definitions.
- **The approved decision rules (EV-O)**: the `not_a_gap_statement`, `conflict_not_shown` and `adjudication_inconsistent` rules.
- **Budget:** no change.
- **Replay compatibility, which must be handled in the same change.** The call key hashes the instruction and the schema. A run recorded before the change, if resumed or re-run, would therefore dispatch new adjudication calls, even for rounds already stored. The workflow re-adjudicates before it reaches the stored round entry. The fix is for the workflow to reuse a round's stored adjudications when the round entry already exists, with zero calls. This preserves the replay guarantee for every recorded run.

## Internal study labels in critic text (O-T12-3)

### Findings (19 saved live runs: 7 EV-T11, 6 set 1, 6 set 2)

| Question | Finding |
| --- | --- |
| Only in transient model output? | **No.** Labels are persisted in candidate revisions: 15 Engine 4 starting rationales; 19 rationales, 3 claims and 2 questions from critic refinements. They are also in 46 of 132 decision reasons, all stored in the Engine 5 ledger and in `logs/verify.json` |
| In final research questions or gap descriptions? | **Yes.** 21 final revisions contain a label, mostly in the rationale. Final claims and questions with labels: 5b `335b` (set 2: "… for S12 …", "What communication costs does S12 incur …") and the EV-T11 probe `c7f4` ("S3 … S10"). 10 final decision reasons contain labels |
| Resolvable to stable study identities? | **Engine 4 labels: yes.** In Engine 4 text, "S1", "S3" are signal IDs (`gaps/signals.py`), persisted in `GapDiscoveryResult.signals` with their basis studies and evidence IDs. **Engine 5 labels: not reliably.** The critic numbers studies `S1…` per call (`critic.py`), the adjudicator does the same per call, and evidence aliases `E1…` are per brief. The label maps are not persisted: the calls table stores only the reply. The labels change between calls. In 5b, the round-2 plan's rewrite says "S10" and the round-2 reassessment's says "S12". Both describe the same stated future conditions, so they very likely mean the same study, but without the label map this cannot be confirmed from the records. Rebuilding the brief from the snapshot recovers them only with the same code version |
| Ambiguity for the dashboard and integration? | **Yes.** "S3" means a signal in Engine 4 text and a study in Engine 5 text. The same Engine 5 label names different studies in different calls, and different labels name the same study. A reader or developer cannot link such text to a study |

### Proposed correction (not implemented; Engine 5 only; no call; no shared contract change)

1. **Validation rule (EV-T07 rule 6, refine).** A refined claim or question that contains a brief-local label (`\b[SEQ]\d{1,2}\b`) is an `invalid_refinement`: the existing fail-closed path, `uncertain`.
   - Rationales may keep labels, made resolvable by item 2.
   - Optionally, also one instruction sentence asking the critic to name studies by title. That is a prompt change, which needs approval and the replay handling described in P-2.
2. **Persist the label maps.** Each critic and adjudication call's `{S-label → study_id}` and `{E-alias → evidence_ids}` is stored in that round's reconciler entry, next to `proposed`. Rationales and reasons then stay resolvable for audit and for the dashboard, without changing `CandidateRevision`.
3. **Integration note for the dashboard.** Render labels only through the persisted maps, with Engine 4 signal IDs resolved through `signals`, and document the namespaces: Engine 4 `S` = signal, Engine 5 `S` = per-call study, `E` = per-brief evidence, `Q` = per-call adjudicator quote.

**Impact on the recorded runs.** Item 1 would have turned 5b `335b`'s round-2 refinements into `uncertain`. The gap already ended `uncertain` (`refined_without_recheck`), so no final outcome in set 2 would change.

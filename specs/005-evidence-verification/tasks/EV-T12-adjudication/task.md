# EV-T12 · Evidence adjudication of reject and retain decisions

**Depends on:** EV-T11 · **Requirements:** EV-05, EV-H, EV-O (new, owner approved 2026-12-12), EV-C (unchanged) · **Status:** Implemented and live-validated 2026-12-12 (two full live sets). Budget decision B-T12: option 1, keep (owner, 2026-12-12). Defect D-T12-1 fixed (owner approved, 2026-12-12). Proposals P-2 and the study-label correction ([proposals.md](proposals.md)) were approved and implemented in [EV-T13](../EV-T13-gap-validity/task.md); P-1 and P-3 stay open. No push or merge

## Why

The EV-T11 audit found a `reject` that passed every EV-05 rule but was not supported by its quotes. The quotes were verbatim, from the cited version, and from the gap's own source study. They said that augmentation helps some models and that "careful design" matters. The gap said that controlled design variations were not reported. The critic's own reason said the evidence "does not report controlled comparisons among design variations".

EV-05 checks citation identity, tier, corpus membership and the search rules. It does not check that the quotes settle the decision. The owner approved adding both deterministic safeguards and a separate semantic adjudicator before merge (2026-12-12).

## Design (rule EV-O)

The layers run in this order. A decision stands only if it passes all of them.

1. **Existing validation, unchanged.** These are the EV-05 / EV-H rules in `validate_items`: aliases, both sides, retain only after a counter search, tier, the forged-ID and corpus-superset checks, and the quote ladder and the study-omission rung (T07-21). Nothing is removed.
2. **Semantic adjudication.** Every `reject` and every `retain` that survives step 1 goes to one batched adjudicator call per critic call (plan or reassessment). The call is made with `structured_call` under strategy `verification`, document `@verification:adjudicate:<stage>:r<round>`, so it is reserved, journaled and replayed like every Engine 5 call. This reuses the DF-T8 pattern (`gaps/decide.py judge_answers`).
3. **Deterministic verdict rules** turn the adjudicator's assessment into "upheld" or "not upheld". The model never decides the outcome itself.
4. **Fail closed.** A decision that is not upheld becomes `uncertain`. This also covers no reply, a missing item, an invalid reply, a timeout or no call left. The proposed decision and the adjudication are kept for the audit. A failed reject never becomes `retain`, and a failed retain never becomes `reject`.

### What the adjudicator sees (isolation, R7)

For each item, it sees:
- the gap's claim, rationale and question;
- the cited quotes, numbered `Q1…`, with their study label, field, tier, location, and a `source_study` flag. The flag marks a study cited by the gap's own revision chain, which is its original source.

Then, in a separate field placed after the evidence, it sees the critic's reason as `reviewer_note`.

Each quote is cut at 1,500 characters at most (or 600, 400, 250, 150 if the call would not fit), and a cut quote carries `quote_truncated: true`. Identical quotes cited on the same side from the same study are merged into one entry that keeps all their evidence IDs (live findings, T12-17 and T12-20).

It **never** sees:
- the proposed outcome;
- which side a quote was cited for (both sides are merged);
- the critic's tier, stop flag or reason codes.

The instruction tells it to assess the evidence before reading the note. This isolation is partial: one call reads everything, and the note may imply the outcome. Full isolation would need a second call per adjudication, which the budget does not allow (see Budget). This is recorded as a limitation.

### What the adjudicator returns (`AdjudicationItemReply`, strict schema)

| Field | Values | Meaning |
| --- | --- | --- |
| `quotes[]` | `{id, relevance: direct \| partial \| unrelated, scope: same \| different \| unclear}` | Per quote: relevance to the claim, and whether it concerns the same population, method and context as the **claim**. The research question is context only (live finding, T12-18) |
| `gap_status` | `contradicted \| confirmed \| not_established` | What the evidence, read on its own, establishes about the claimed gap |
| `strength` | `entails \| partial` | Whether the evidence fully establishes `gap_status`, or the conclusion would go beyond it |
| `extraction_error` | bool | True only if a `source_study` quote explicitly reports what the claim says is missing, so the gap was extracted wrongly |
| `note_stance` | `contradicted \| confirmed \| not_established \| mixed` | What the reviewer's note itself says about the gap |
| `reason` | ≤ 400 characters | A short explanation |

### Verdict rules (deterministic)

A `reject` is upheld only if all of these hold. Otherwise it becomes `uncertain`, with `adjudication_failed` plus the listed codes.

| Rule | Code when it fails |
| --- | --- |
| `gap_status == "contradicted"` | `evidence_does_not_contradict` |
| `strength == "entails"` | `exceeds_evidence` |
| At least one **conflicting** quote is `direct` and `same` scope | `irrelevant_evidence` (no direct quote), or `scope_mismatch` (direct, but none in the same scope) |
| `note_stance` is `contradicted` or `mixed`, meaning the note does not contradict the reject (live finding, T12-19) | `critic_reason_contradicts` |
| If every direct, same-scope conflicting quote is from a source study, then `extraction_error` | `self_source_only` |

A `retain` is upheld only if all of these hold:
- `gap_status == "confirmed"` (else `evidence_does_not_confirm`);
- `strength == "entails"` (else `exceeds_evidence`);
- at least one **supporting** quote is `direct` and `same` scope (else `irrelevant_evidence` / `scope_mismatch`);
- `note_stance` is `confirmed` or `mixed`, meaning the note does not contradict the retain (else `critic_reason_contradicts`). A note that confirms the claim and adds that the research question is still open is consistent with a gap (live finding, T12-19).

An upheld retain gets `retention`:
- `verified` when its tier is `verified` (full-text support, adjudicated);
- `provisional` when its tier is `abstract`.

Every upheld retain also carries `counter_search_bounded`. Finding no counter-evidence in a bounded search is never proof of novelty or of the gap (R6).

An upheld decision keeps the critic's outcome, tier, evidence IDs and stop flag. It gains the code `adjudicated` (plus `counter_search_bounded` for a retain).

The other outcomes need no adjudication:
- `uncertain` is already the fail-closed state.
- `refine` creates a new revision that is judged again later.

### Self-source rule (R2)

- A reject whose only decisive evidence is from the gap's own source study does not stand on that citation alone. It must be adjudicated with `extraction_error: true`, which means the source explicitly shows the gap was extracted wrongly.
- Without a usable adjudication it fails like any other decision.
- "Source study" means a study holding any evidence ID cited by a revision of the gap's chain. These are the evidence IDs the gap was built from.

### Failed plan rejects (fail closed, not unsearched)

A plan-stage `reject` that is not upheld becomes `uncertain`, with the revision's keyword counter query (`keyword_query`). The gap is then still searched in that round, instead of being stopped by an unsupported reject.

### Budget (R8; EV-C and EV-I unchanged)

- Adjudication shares the round's 8 calls and the run's 16. No limit is raised.
- **Batching:** one call per critic call that has any reject or retain, covering all its items (at most 5). That is at most 2 a round: the plan's adjudication only when the plan rejected something, and the reassessment's.
- **Reserve:**
  - The checks keep 2 calls back, `min(4, round_left − 2)`: one for the reassessment and one for its adjudication. In practice the checks used 1 call each live (EV-T12 investigation below), so no check is lost in a normal round.
  - Screening keeps 2 calls of the run-wide 16 back.
  - The plan's adjudication may use only what leaves 2 calls for the reassessment and its adjudication.
  - The reassessment keeps 1 call for its adjudication when at least 2 are left.
- **Retries:** the adjudicator gets `min(1 + retries, calls left)` attempts. With no call left, every reject and retain of that critic call fails closed with `adjudication_unavailable`.
- The full-text checks are **kept** (R9). Their reserved second call (verify) was never used live, and adjudication takes its room only when needed.

### Replay, provenance and audit

- The adjudication payload is deterministic (stable order, no clock), so a settled call replays with 0 calls.
- The reconciler stores, under the round's `plan`/`reassess` entry, the proposed decisions as `proposed` and the adjudications as `adjudications`, next to the decisions it applies. A resumed run rebuilds the same state.
- `RoundOutcome.adjudications` lists each adjudication: gap, revision, stage, proposed outcome, upheld or not, codes, retention, and the adjudicator's per-quote assessment and reason.
- `CriticDecision.retention` is `verified`, `provisional` or `None`. It defaults to `None`, so stored results still load.

### Entry points

- `run_verification(..., adjudicate=True)`. The CLI always adjudicates and has no flag to turn it off.
- The EV-T09/T10 tests pin the critic layer alone with `adjudicate=False`, and their assertions are unchanged. The EV-T12 tests cover the layered path, including S1 end to end, crash and replay.

## Investigation: why 23 live checks verified nothing (R9)

Read-only, over the 7 EV-T11 runs (`verification_on_demand` calls and the stored checks):

- **Calls.** Every check made exactly 1 call, the read. No check reached its verify call, so 23 of the 46 reserved calls were unused.
- **15 of 23: no claim.** (Corrected 2026-12-12 from the persisted records; the first version said 13 and 11, which did not add up to 23.)
  - In 13, the reader returned `claim: null` with a follow-up question, and the check ended `unresolved` / `iteration_limit` (`max_iterations=1`).
  - In 2, the output was not JSON (`invalid_output`).
- **8 of 23: an absence claim.** The reader returned a claim such as "the study does not establish…" or "the supplied passages do not establish…". Engine 2's citation check rejected all 8 (`uncited_claim_terms`, `uncited_metric_terms`), because an absence claim uses terms the quotes do not contain. That check is built for positive claims.
- **Cause.**
  - The check asks the gap's open research question ("how does X compare with Y…"), which a newly found study rarely answers.
  - None of the 23 new full texts reported a positive counterexample. That agrees with the 11 retains.
  - The checks behaved as designed and found no counter-evidence. But "found nothing" is reported as `unresolved` / `evidence_found_unverified`, not as a negative result.
- **Not changed here** (R9: no removal on this sample).
  - Proposed follow-up, needing an owner decision: ask a claim-directed question ("Does this study report results that address: <claim>? Quote them."), and record a reader's "not addressed" answer as a negative check rather than an unverified claim.
  - Halving the per-check reservation (1 call) would free 2 calls a round. It is not done, because a positive counterexample needs the verify call.

## As built and live findings (2026-12-12)

Live audit details: [evaluation.md](evaluation.md).
- The first live set showed four defects, all of which failed supported decisions closed. They were fixed spec first (T12-17 to T12-20).
- The fixed adjudicator then agreed with the manual audit on 17 of 18 decisions, and gave the same upheld verdicts on two passes.
- It upheld no reject. Every proposed reject in the sample was unsupported.

### Budget finding B-T12 (owner decided 2026-12-12: option 1, keep)

**Owner decision (2026-12-12).** Keep the budget policy unchanged: at most 8 calls a round and 16 a run, the adjudication reserve kept, and plan-stage rejects still adjudicated. Evidence integrity takes priority over extra full-text checks; the current sample does not justify a higher budget or weaker adjudication. Every check skipped for budget is recorded: it stays in the round's `checks` with `status: skipped` and `reason: verification_budget` (`gaps/decide.py run_checks`), and every validation report counts them. No code changed for this decision.

The analysis behind the decision:

The adjudication reserve keeps one call for the reassessment's adjudication. With it, the checks get `min(4, round_left − 2)` calls instead of `min(4, round_left − 1)`. A check starts only with at least 2 calls left (read and verify).
- **Effect.** In the live runs a round often had 3 calls for checks. The first check used 1 call, which left 1, so the second check was skipped (`verification_budget`). This happened in 4 of 12 rounds (2a r2, 5a r1, 5a r2, 5b r1); EV-T11 had none.
- **What it cost.** No check verified anything in either EV-T11 (23 checks) or EV-T12, so the skipped checks cost no evidence in this sample. But that is a limited sample (R9).
- **This reduces the EV-I check capacity within the unchanged caps.** It raises no budget, but it is a trade-off the owner should decide. The options:
  1. **Keep (current).** Adjudication has priority, so a decision is never left unadjudicated for lack of calls, and a second check can be skipped.
  2. **Let a check start with 1 call left.** Its read always runs; a verify needs a second call and otherwise ends `evidence_found_unverified`. This keeps two reads a round within the same caps. It changes the DF-T8/EV-T09 check rule.
  3. **Raise the per-round cap from 8 to 9.** The run cap of 16 stays. This is a budget increase and needs approval.
  4. **Do not adjudicate plan-stage rejects.** A plan reject would become `uncertain` and still be searched, so the reassessment's single adjudication covers it. This saves 1 call when the plan rejects, but changes EV-H (a plan reject stops the search).

## Limitations (EV-T12)

- **L-T12-1 · Partial isolation.** One call reads the evidence and then the note. The note may reveal the critic's leaning. Full isolation needs a second call per critic call.
- **L-T12-2 · Small sample.** 18 audited decisions from 6 runs on 3 topics, audited by one reviewer (the AI, not the owner). The accuracy numbers are indicative, not experimental results.
- **L-T12-3 · Gap well-formedness.** The adjudicator checks that the quotes support the claim text, not whether the claim is a well-formed gap (4a fbd0: a restated finding was upheld).
- **L-T12-4 · Absence claims.** "X is not reported" claims confirmed only by an abstract stay `uncertain` (4b d980, 5b 4800). This is by design, since an abstract's silence is not the paper's, but it lowers the retain rate.
- **L-T12-5 · More uncertainty (resolved by set 2).** Set 1 (v1) kept 4 of 12 gaps. Set 2 (v2, the same six jobs, unchanged budget) kept 10 of 12. The manual audit supports 9 of the 10 as gaps; no supported decision was failed closed. See [evaluation.md](evaluation.md), section 5.
- **L-T12-7 · Carried-forward codes (defect D-T12-1, fixed 2026-12-12).** A retain carried forward at finalize used to lose its codes, and so the R6 warning `counter_search_bounded`. Finalize now keeps the earlier codes and adds `carried_forward` once (T12-21 to T12-24). Runs recorded before the fix keep their stored final codes, since a stored `final` is replayed as recorded; their round adjudication records hold the full codes.
- **L-T12-9 · Brief-local labels in persisted text.** Critic and Engine 4 text can name studies and evidence by per-call labels ("S12", "E37"), which cannot be resolved reliably from the records. See [proposals.md](proposals.md). *Addressed in EV-T13 for new runs: label rule and stored label maps; older runs stay explicitly unresolved.*
- **L-T12-8 · Restated findings are judged inconsistently (O-T12-1, O-T12-2).** The same claim and quote were `confirmed` in one round and `contradicted` in the next. A reject arguing "this is a finding, not a gap" cannot pass `self_source_only`. Both belong to proposal P-2. *Addressed in EV-T13: gap form and the consistency rule. O-T12-2 is unchanged, because the reject rules are kept by the owner's instruction.*
- **L-T12-6 · The checks (R9) are unchanged.** The claim-directed check question proposed above is not implemented.

## Limitations that need separate proposals (owner instruction, 2026-12-12)

The owner ruled that these three must not change within EV-T12. Each needs its own proposal and approval before any implementation.

### P-1 · Full-text checks ask the open question and accept only positive claims

- **What happens.** A check asks the gap's open research question of a newly found full text. The reader's answer then passes Engine 2's citation check only if it is a positive claim whose terms appear in the quotes. A "the study does not report X" answer is always rejected (`uncited_claim_terms`, `uncited_metric_terms`), and a reader that finds nothing usually asks a follow-up and ends `iteration_limit`.
- **Impact on finding genuine gaps.**
  - A check can only ever produce counter-evidence (a positive finding that would weaken a gap). It can never produce verified evidence that a new study leaves the gap open. So the full-text checks cannot raise a gap from `provisional` to `verified` retention; only the critic's own full-text citations can.
  - A real counterexample is found only if the new study answers the open question directly. A study that reports a partial or differently phrased result that contradicts the claim is likely missed, so a false gap can survive as `provisional`.
  - Because "found nothing" is recorded as `unresolved` / `evidence_found_unverified`, not as a negative result, the checks add cost (1 call each) without adding information in either direction. With the adjudication reserve (B-T12), this also means a second check in a round is sometimes skipped.
  - Net effect: the retain decisions rest on the critic's reading of abstracts and the original full texts. The checks are a narrow safety net against a direct counterexample, not evidence for a gap.
- **Proposal direction (not approved).** A claim-directed question, and a recorded negative answer ("not addressed") distinct from an unverified claim. See the R9 investigation above.

### P-2 · Reported findings restated as gaps (L-T12-3)

The full technical proposal (cause, a no-extra-call design, Engine 4 vs Engine 5, fixtures and acceptance) is in [proposals.md](proposals.md).

- **What happens.** The adjudicator checks that the quotes support the claim's wording. It does not check that the claim is a gap. A claim such as "study S reports that X improves Y" restates a finding; a supporting quote makes the adjudicator return `confirmed` / `entails`, and the retain is upheld (4a `fbd0`, round 1).
- **Impact.** A retained "gap" may be a finding rather than missing knowledge, and is reported as if it were a gap. The adjudicator gives it no warning code.
- **Proposal direction.** A well-formedness check of the claim (absence, conflict or limitation form) before or within adjudication, either a deterministic shape rule or an extra field in the adjudicator reply. Both change the decision rules (EV-O) and need approval.
- **Decision (owner, 2026-12-12).** Approved as an extra field in the same adjudication call; implemented in [EV-T13](../EV-T13-gap-validity/task.md).

### P-3 · Partial exposure to the critic's reasoning (L-T12-1)

- **What happens.** The adjudicator never sees the proposed outcome, the side of a quote or the critic's tier. But the same call reads the critic's reason (`reviewer_note`) after the evidence, and the note often implies the outcome.
- **Impact.** Confirmation bias is reduced, not removed. The quote assessment (`relevance`, `scope`, `gap_status`, `strength`) could still be pulled toward the note. The deterministic rules limit the damage: a reject still needs a direct, same-scope contradicting quote, and a note that contradicts the decision fails it.
- **Proposal direction (not approved).** A second, note-free call per critic call for the evidence assessment, with the note compared only afterwards. That doubles adjudication calls (up to 4 a round) and conflicts with the 8-call round cap that the owner kept (B-T12), so it needs a budget decision first.

## Files

- New: `src/research_gap/verification/adjudicator.py`, `tests/verification/test_adjudicator.py`.
- Edit:
  - `src/research_gap/verification/contracts.py`: the reply schema, `Adjudication`, `CriticDecision.retention` and `RoundOutcome.adjudications`.
  - `src/research_gap/verification/reconciler.py`: store `proposed` and `adjudications`.
  - `src/research_gap/verification/workflow.py`: calls, reserves and the `adjudicate` flag.
  - `tests/verification/fakes.py`: `ScriptedAdjudicator` and the `RoutedModel` route.
  - The test helpers: `adjudicate=False` for the EV-T09/T10 tests.
  - The specs: `spec.md` (EV-O), `tasks.md` and `verification.md`.
- Not touched: the shared `contracts.py`, `jobs/`, `pyproject.toml` and the SQLite schema.

## Out of scope

Changing the check question (proposed above), a second adjudication call for full isolation, a different model for the adjudicator, and merging.

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full offline suite.
- [x] Live validation on copied job folders is recorded. It covers the EV-T11 probe reject and the previously tested ideas 2, 4 and 5, runs a and b (set 1 with v1, set 2 with v2).
- [x] A manually reviewed evidence audit is recorded, with semantic accuracy, decision stability, calls, runtime, coverage and limitations.
- [ ] Nothing is pushed or merged before the owner reviews the results.

# EV-T12 · Evaluation

**Test file:** `tests/verification/test_adjudicator.py`. The tests use the `engine5-critic-v1` jobs (`Engine5Job`) with a scripted critic and a scripted adjudicator (`ScriptedAdjudicator`), plus the EV-T11 probe case as a frozen regression fixture.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T12-1 | **The EV-T11 probe reject.** Its claim, the critic's reason and the 3 abstract quotes, from the gap's source study. The adjudicator finds `not_established` and a `mixed` note | `uncertain`, with `adjudication_failed`, `evidence_does_not_contradict`, `critic_reason_contradicts` and `self_source_only`. The proposed reject and the adjudication are recorded. Never `retain` |
| T12-2 | **Self-source-only reject.** All conflicting quotes are from the source study. The evidence contradicts the gap, but `extraction_error` is false | `uncertain`, with `self_source_only` |
| T12-3 | **Legitimate correction.** Same as T12-2, but the source quote explicitly reports what the claim says is missing (`extraction_error` true) | The `reject` stands (`adjudicated`) |
| T12-4 | **Irrelevant external citation.** A reject citing another study, whose quotes are `unrelated` | `uncertain`, with `irrelevant_evidence`. A quote that is `direct` but in a `different` scope gives `scope_mismatch` |
| T12-5 | **Contradictory critic reasoning.** The evidence contradicts the gap, but the critic's note `confirmed`s it | `uncertain`, with `critic_reason_contradicts` |
| T12-6 | **Partial evidence and truncated brief.** `strength: partial`. Separately, a reject from a `brief_truncated` call | `exceeds_evidence` gives `uncertain`. A truncated-brief decision is adjudicated like any other, keeps `brief_truncated`, and is upheld only by the same rules |
| T12-7 | **Adjudicator failure.** An invalid reply until the cap, a timeout (the model raises), and budget exhaustion (0 calls left) | Every reject and retain of that call is `uncertain`, with `adjudication_unavailable` and the error. No call is made when none is left. Nothing becomes `retain` |
| T12-8 | **Zero-call replay.** S1 with adjudication, run twice; then a crash inside the reassessment's adjudication call, then a resume | The second run makes 0 calls and returns identical JSON. The resume duplicates no row, makes at most 1 extra call and ends equal to the uninterrupted run |
| T12-9 | **Retention.** A retain upheld at the verified tier, and another at the abstract tier | `retention` `verified` and `provisional`. Both carry `counter_search_bounded` |
| T12-10 | **Missing item.** The reply omits one decision's item | That decision is `uncertain` (`adjudication_missing_item`); the others are judged normally |
| T12-11 | **Isolation.** Inspect the payload | No proposed outcome, no side labels, no critic tier, stop flag or codes, and no raw IDs. Quotes are merged from both sides, and `reviewer_note` comes after the evidence |
| T12-12 | **Budget.** S1 end to end with an adjudicator that upholds every item | Same final outcomes as frozen S1 (EV-V01). Each round ≤ 8 calls and the run ≤ 16. Every adjudication fits in the round's reserve. The checks keep `min(4, round_left − 2)` |
| T12-13 | **Failed plan reject is still searched.** A plan reject that is not upheld | `uncertain` in the plan, with the keyword counter query. That round's search covers it |
| T12-14 | **Existing validation preserved.** A forged evidence ID, an unknown alias and a retain before the search | Rejected by the EV-T07 rules before any adjudication call, exactly as before. The EV-T07/T08/T09/T10 suites pass unchanged |
| T12-15 | **Provenance.** `RoundOutcome.adjudications` and the reconciler entries | Each adjudication records the gap, revision, stage, proposed outcome, upheld flag, codes, retention, per-quote assessment and reason. The stored `proposed` decisions match the critic's |
| T12-17 | **Long quotes (live finding).** A cited passage longer than 600 characters, whose decisive words come after character 600 | The adjudicator gets up to 1,500 characters per quote. A quote cut to fit carries `quote_truncated: true`, and the instruction says a cut quote is not evidence of absence |
| T12-18 | **Scope against the claim (live finding).** Inspect the instruction | Scope is judged against the claim; the research question is context only |
| T12-19 | **The note rule fails only on contradiction (live finding).** `note_stance` is `mixed` or `not_established` on an otherwise upheld retain, and `contradicted` on a retain | `mixed` passes the note rule. `not_established` and the opposite stance fail it (`critic_reason_contradicts`). The same holds for a reject |
| T12-20 | **Duplicate quotes (live finding).** One sentence cited through 3 evidence references on the same side | One `Q` entry, which keeps all 3 evidence IDs |
| T12-21 | **Carry-forward keeps the codes (D-T12-1).** A verified retain, a provisional retain and a reject, each upheld in round 1 (one also from a `brief_truncated` call), finalized on a later corpus | Each final copy keeps its outcome, evidence IDs, tier, retention and revision, moves to the final corpus with stage `finalize`, and has its earlier codes in order followed by `carried_forward`: `adjudicated` and `counter_search_bounded` stay on both retains |
| T12-22 | **No duplicate codes (D-T12-1).** A resolved decision that already carries `carried_forward` | The final copy carries it once |
| T12-23 | **Replay of a finalized run (D-T12-1).** Rebuild the reconciler from the ledger and finalize again | The same final decisions and codes, no new ledger row, no duplicated code |
| T12-24 | **End to end (D-T12-1).** S1 with an upholding adjudicator | The carried-forward G1, G2 and G5 keep `adjudicated`; G2 (provisional retain) keeps `counter_search_bounded`; each ends with `carried_forward`. The zero-call replay is identical |
| T12-16 | **The CLI adjudicates.** `main` with a model that has no adjudicator route | The run reaches the adjudicator. There is no option to turn it off |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_adjudicator.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Live validation (owner approved, copied job folders only)

1. **The EV-T11 probe case.** Adjudicate the stored probe reject live on a copy of the probe job: 1 call through the same `adjudicate` function, with the stored brief. Expected: not upheld. Record the reply.
2. **Previously tested ideas.** Run Engine 5 with adjudication on new copies of the DF-T9 jobs 2a, 4a, 5a, 2b, 4b and 5b. For each, record:
   - calls per round and run, and wall time;
   - outcomes, retention and adjudication codes;
   - coverage;
   - replay calls (must be 0);
   - a comparison with the EV-T11 run on the same job.
3. **Manual audit.** In at least 3 runs, review every adjudicated decision: is the quote relevant and in the same scope, does it entail the decision, and did the adjudicator agree? Report the adjudicator's agreement with the manual review (semantic accuracy).

## Pass rule

T12-1 to T12-20 pass, the full offline suite passes, and the live validation and audit are recorded.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T12 (before the live findings) | `unittest verification.test_adjudicator` | `Ran 26 tests — OK` | T12-1 to T12-16 |
| 2026-12-12 | EV-T12 (before the live findings) | `unittest discover -s tests` | `Ran 639 tests in 716.705s — OK (skipped=4)` | The EV-T09/T10 tests are unchanged, and they run the critic alone (`adjudicate=False`) |
| 2026-12-12 | EV-T12 (after the live findings) | `unittest verification.test_adjudicator` | `Ran 30 tests — OK` | Adds T12-17 to T12-20 |
| 2026-12-12 | EV-T12 (after the live findings) | `unittest discover -s tests` | `Ran 643 tests in 636.456s — OK (skipped=4)` | |
| 2026-12-12 | `bf5be4a` (validation set 2; only docs changed) | `unittest discover -s tests` | `Ran 643 tests in 575.040s — OK (skipped=4)` | Run after the six set-2 live runs |
| 2026-12-12 | D-T12-1 fix | `unittest discover -s tests -v` | `Ran 647 tests in 505.949s — OK (skipped=4)`: 647 collected, 643 passed, 4 skipped, 0 failed, 0 errors | Adds T12-21 to T12-24 (test_adjudicator: 34 tests). The 4 skips need the pinned offline MiniLM or BGE models (test_reranking 1, test_token_chunking 3), as before |

## Live validation (2026-12-12, owner approved, copied job folders only)

These are live demonstrations on public topics, not experimental results. The model is `chatgpt/gpt-6-luna` through OmniRoute.

### 1. Full runs with adjudicator v1 (fresh copies of the DF-T9 jobs)

Each run used a new folder `.local/live-ev12-<x>-2026-12-12`, copied from the untouched `.local/live-dft9-<x>-2026-12-12`. Each run was then replayed.

| Run | Calls (per round) | Seconds | Final decisions | Adjudications (upheld / not) | Checks skipped for budget | Replay |
| --- | --- | --- | --- | --- | --- | --- |
| 2a | 11 (5, 6) | 369 | 1 uncertain (`refined_without_recheck`) | 0 | 1 | identical, 0 calls |
| 4a | 13 (6, 7) | 348 | 1 retain (verified retention), 2 uncertain | 1 / 3 | 0 | identical, 0 calls |
| 5a | 15 (7, 8) | 339 | 1 uncertain | 0 / 4 | 2 | identical, 0 calls |
| 2b | 9 (2, 7) | 190 | 1 uncertain | 0 / 1 | 0 | identical, 0 calls |
| 4b | 12 (7, 5) | 287 | 2 retain (verified retention), 1 uncertain | 2 / 2 | 0 | identical, 0 calls |
| 5b | 14 (7, 7) | 387 | 1 retain (verified retention), 2 uncertain | 1 / 3 | 1 | identical, 0 calls |

- All runs stayed within the limits: at most 8 calls a round (5a round 2 used exactly 8) and at most 16 a run (9–15 used).
- Adjudication made 1–2 calls a round. No adjudication call failed.
- The `partial` statuses (4a, 5a, 5b) come from CORE search coverage (`partial` or `failed`), not from adjudication.
- In EV-T11 the same six jobs ended with 11 retain and 0 reject. Here they end with 4 retain (all verified retention), 0 reject and 8 uncertain.
- Two of the changes did not come from adjudication: in 2a the live critic refined the gap instead of retaining it, and 4b had different critic proposals.

### 2. The EV-T11 probe reject (1 call per check)

The stored reject was rebuilt on a temp copy and sent through `adjudicate`. Results: v1 not upheld; v2 not upheld in both passes. The codes were `evidence_does_not_contradict`, `exceeds_evidence`, `critic_reason_contradicts` and `self_source_only` (plus `irrelevant_evidence` in v1 and in v2's second pass). Adjudicator v1 said the quotes "do not establish whether controlled design variations were compared… The reviewer note states that those comparisons are not reported."

### 3. Manual evidence audit and the fixes it caused

I read every adjudicated decision with its full cited text: 17 made inside the runs, plus the probe. Each was labelled "decision supported by its quotes" or "not supported".

| Finding | Runs | Cause | Fix (spec first) |
| --- | --- | --- | --- |
| A supported retain was failed because the decisive words came after the 600-character cut | 4a 6078 | Quotes were cut at 600 characters, and the adjudicator was not told | T12-17: up to 1,500 characters, with `quote_truncated` and an instruction that cut text is unknown, not absent |
| Supported retains were failed with `scope_mismatch` | 5a ×2 | Scope was judged against the narrower research question, not the claim | T12-18: judge scope against the claim |
| A supported verified retain was failed because the note was judged `mixed` | 2b | The note rule required exactly `confirmed`, but a note that confirms the claim and says the question is still open is consistent with it | T12-19: only a contradicting note fails |
| The same sentence was sent 3 times | 4b, 5b | Each evidence reference was its own entry | T12-20: identical quotes are merged |

### 4. Controlled re-adjudication with v2 (the same 18 decisions, twice)

Every recorded proposal was re-adjudicated with the fixed adjudicator: the same proposals and snapshot evidence, on fresh temp copies. This made 2 passes of 13 batched calls each, with 0 errors.

| Measure | v1 (in the runs) | v2 |
| --- | --- | --- |
| Agreement with the manual audit | 14 / 18 | **17 / 18** |
| Unsupported decisions upheld | 0 | 1 (4a fbd0 round 1, see below) |
| Supported decisions failed closed | 4 | 0 |
| Proposed rejects upheld | 0 / 4 (all 4 unsupported) | 0 / 4 |
| Upheld or not, pass 1 vs pass 2 | — | 18 / 18 identical (reason codes differed in 4) |

Notes on the audit labels:
- **5b 4800 (both rounds):** first labelled "supported, failed by truncation". On reading the full passage, the claim's "extreme non-IID hospital data" clause appears in no quote, so `uncertain` is defensible. v1 reached that answer for the wrong reason (it never saw the passage); v2 sees the full passage and gives the right reason.
- **4a fbd0 round 1:** the claim restates a reported finding ("ensembles improved prediction for some services"). The gap itself is only in the question (the size of the gain). v2 upholds the retain because the quote confirms the claim's text. The audit labels it not supported, because the retained text is not a gap. The adjudicator checks that evidence supports a claim, not whether the claim is well formed as a gap (limitation L-T12-3).

### 5. Validation set 2: full runs with adjudicator v2 (owner approved 2026-12-12)

**Conditions.**
- Owner decision B-T12 option 1: the budget is unchanged.
- Code at `bf5be4a`. No prompt, rule, dataset or acceptance criterion changed during the runs.
- Each run used a new folder `.local/live-ev12v2-<x>-2026-12-12`, copied from the untouched `.local/live-dft9-<x>-2026-12-12`, and was then replayed.
- Set 1 (section 1) and the EV-T11 runs (`.local/live-ev-<x>-2026-12-12`) are kept unchanged.
- Model: `chatgpt/gpt-6-luna` through OmniRoute.

| Run | Calls (per round) | Adjudication calls | Seconds (run / wall) | Final decisions | Checks: run / skipped for budget | Status | Replay |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2a | 11 (4, 7) | 1 | 246 / 253 | 1 retain (verified) | 1 / 1 (round 2) | partial (CORE failed in round 1) | identical, 0 calls |
| 4a | 14 (7, 7) | 3 | 440 / 444 | 2 retain (verified), 1 uncertain | 2 / 1 (round 2) | partial (CORE partial in round 1) | identical, 0 calls |
| 5a | 7 (7) | 1 | 150 / 157 | 1 retain (provisional) | 2 / 0 | complete | identical, 0 calls |
| 2b | 7 (7) | 1 | 190 / 197 | 1 retain (verified) | 2 / 0 | complete | identical, 0 calls |
| 4b | 13 (7, 6) | 2 | 319 / 324 | 3 retain (2 verified, 1 provisional) | 3 / 0 | complete | identical, 0 calls |
| 5b | 12 (7, 5) | 1 | 318 / 323 | 2 retain (verified), 1 uncertain | 4 / 0 | complete | identical, 0 calls |
| **Total** | **64** (7–14 a run, at most 7 a round) | **9** (15 items, 0 errors) | 150–440, mean 277 | **10 retain (8 verified, 2 provisional), 0 reject, 2 uncertain** | 14 / 2 | | 6 / 6 identical |

- **Replay.** The replay command wrote byte-identical JSON with the same `model_calls` total, so it made no new calls.
- **Checks.**
  - No check verified anything.
  - 11 checks ended `unresolved` / `iteration_limit`. 3 ended `evidence_found_unverified`: `clause_support_not_established`, `call_or_token_budget_or_unresolved_attempt` and `uncited_metric_terms`.
  - Two checks reached their verify call (2a round 2, 4a round 1). Two did in set 1 as well; no EV-T11 check did.
  - The 2 checks skipped for budget are recorded in their round's `checks` as `skipped` / `verification_budget`.

**Comparison over the same six jobs**

| Measure | EV-T11 (no adjudication) | EV-T12 set 1 (v1) | EV-T12 set 2 (v2) |
| --- | --- | --- | --- |
| Retain / reject / uncertain | 11 / 0 / 1 | 4 / 0 / 8 | 10 / 0 / 2 |
| Retention verified / provisional | n/a | 4 / 0 | 8 / 2 |
| Calls a run (total) | 6–12 (59) | 9–15 (74) | 7–14 (64) |
| Most calls in a round | 6 | 8 | 7 |
| Seconds a run (mean) | 112–295 (216) | 190–387 (320) | 150–440 (277) |
| Checks planned / run / skipped for budget / verified | 19 / 19 / 0 / 0 | 19 / 15 / 4 / 0 | 16 / 14 / 2 / 0 |

EV-T11's one reject was in the separate probe job, which v1 and v2 both fail closed (section 2).

**Count reconciliation (2026-12-12, from the persisted `logs/verify.json` of every run).**
- *Checks.* A round's `checks` list holds every planned check, including those skipped for budget. "Planned" counts the list; "run" counts the checks that made at least one call. An earlier version of this table labelled the planned count "run" (16 for set 2), while the text said 14. Set 2: 16 planned, 14 run (12 with 1 call, 2 with 2 calls), 2 skipped (`verification_budget`). Set 1: 19 planned, 15 run (13 with 1 call, 2 with 2), 4 skipped. EV-T11, six jobs: 19 planned and run (each 1 call), 0 skipped; with the probe job, 23.
- *EV-T11 decisions.* The EV-T11 record counts 14 final decisions over its **7** runs: 11 retain, 1 reject, 2 uncertain. The probe job contributed the reject and one uncertain (`context_limit`, before fix 3). It was a new job, not a DF-T9 copy, so it is not in the six-job comparison here, which is 11 retain, 0 reject, 1 uncertain (5b `refined_without_recheck`). Both figures match the persisted records; they differ only in scope.

Per gap (the gap IDs come from the DF-T9 originals; the critic's claims differ between runs):

| Gap | EV-T11 | Set 1 | Set 2 |
| --- | --- | --- | --- |
| 2a 8ac4 | retain | uncertain (`refined_without_recheck`) | retain, verified |
| 4a d34d | retain | retain, verified | retain, verified |
| 4a 6078 | retain | uncertain (`refined_without_recheck`) | retain, verified |
| 4a fbd0 | retain | uncertain | uncertain |
| 5a 1de2 | retain | uncertain (`scope_mismatch`, defect T12-18) | retain, provisional |
| 2b 704b | retain | uncertain (`critic_reason_contradicts`, defect T12-19) | retain, verified |
| 4b 6023 | retain | retain, verified | retain, verified |
| 4b 917e | retain | retain, verified | retain, verified |
| 4b d980 | retain | uncertain | retain, provisional |
| 5b 4800 | uncertain | uncertain | retain, verified |
| 5b 335b | retain | uncertain | uncertain (`refined_without_recheck`) |
| 5b ae4f | retain | retain, verified | retain, verified |

**Manual evidence audit (all 15 adjudications, with the full text of every merged quote).** The reviewer is the AI, not the owner.

| Gap, round, stage | Proposed → result | Evidence (study, location) | Audit label | Agrees |
| --- | --- | --- | --- | --- |
| 2a 8ac4 r2 reassess | retain → upheld, verified | PaperQA, arXiv 2312.07559v2 p. 9: authors assume the papers are correct and call journal name and citation count unfaithful quality signals | Supported: an author-stated limitation | yes |
| 2b 704b r1 reassess | retain → upheld, verified | the same passage | Supported | yes |
| 4a d34d r1 reassess | retain → upheld, verified | W4392234433 p. 21: edge direction not adequately considered; a directed model is planned | Supported: a limitation and future work | yes |
| 4a 6078 r1 reassess | retain → upheld, verified | the same passage, its last sentences (temporal information, dynamic GNN) | Supported | yes |
| 4a fbd0 r1 reassess | retain → upheld, provisional | W2998369447 abstract: "performance dropped … improved with simple ensemble techniques for some services" | **Not a gap: a restated finding** (P-2) | **no** (false uphold) |
| 4a fbd0 r2 plan | reject → not upheld (`self_source_only`) | the same abstract | The critic's argument ("restates a finding") is right; under EV-O a source-only reject needs `extraction_error`, which is defined for claims of something missing, so it fails closed | yes by rule (see O-T12-2) |
| 4a fbd0 r2 reassess | retain → not upheld (`evidence_does_not_confirm`) | the same abstract | Correctly failed | yes |
| 4b 6023 r1 reassess | retain → upheld, verified | W2998369447 p. 7: label propagation and spreading named as future work | Supported | yes |
| 4b 917e r1 reassess | retain → upheld, verified | W4392234433 p. 21 | Supported | yes |
| 4b d980 r1 reassess | retain → upheld, provisional | W7166807604 abstract: "limited benefits on non-graph models … complementary gains for graph-based models in a model-dependent manner" | **Not a gap: a restated finding** (P-2) | **no** |
| 4b d980 r2 reassess | retain → upheld, provisional | the same abstract | **Not a gap** (P-2) | **no** |
| 5a 1de2 r1 reassess | retain → upheld, provisional | W4414946870 and W7168150577 abstracts: communication costs and efficiency named as open challenges | Supported at abstract tier; provisional is right | yes |
| 5b 4800 r1 reassess | retain → upheld, verified | W7211913511 p. 15, two merged passages: ">50 clients, asynchronous updates, … straggler handling" as future priorities | Supported (the claim no longer has set 1's unsupported non-IID clause) | yes |
| 5b ae4f r1 reassess | retain → upheld, verified | W7211913511 p. 15: simulation, modest dataset, external validation pending, >10,000 images as a priority | Supported | yes |
| 5b 335b r1 reassess | retain → not upheld (`evidence_does_not_confirm`, `exceeds_evidence`, `irrelevant_evidence`) | the same p. 15 passages, which say nothing about communication costs | Correctly failed: an absence claim with no quote on the subject | yes |

- **Agreement:** 12 of 15 adjudications agree with the audit. All 3 disagreements are upholds of a restated finding, the known limitation L-T12-3 / P-2.
- **Final retains:** 9 of 10 are supported gaps (8 verified, 1 provisional). The tenth, 4b d980 (provisional), is a restated finding.
- **Final uncertain:** both are correct.
  - 4a fbd0: a restated finding, failed by the adjudicator in round 2.
  - 5b 335b: an unsupported absence claim, failed in round 1. Its refinements were then not rechecked (`refined_without_recheck`).
- **Supported decisions failed closed:** 0, so no valid retain was downgraded.
- **Rejects:** 1 proposed, 0 upheld.
- **Earlier defects recurred:** none.
  - T12-17 (truncation): no decision failed on missing text, and the reasons for 4a p. 21 and 5b p. 15 cite text beyond 600 characters.
  - T12-18: no `scope_mismatch` code.
  - T12-19: no `critic_reason_contradicts` code.
  - T12-20: duplicates were merged (2 quotes carry 2 evidence IDs each), and no sentence was repeated.

**New findings in set 2 (documented; nothing changed, owner decision needed)**

- **D-T12-1 · A carried-forward retain loses its adjudication codes in the final result.** *Fixed after owner approval (2026-12-12); see section 6.* The reconciler's finalize step replaces the reason codes with `("carried_forward",)` (`reconciler.py`, `finalize`). The decision keeps `retention: verified`, and the round's adjudication record keeps `adjudicated` and `counter_search_bounded`. But the final decision no longer carries the R6 warning `counter_search_bounded`.
  - Affected: 6 of 10 final retains in set 2 and 4 of 4 in set 1 (all the early-stopped ones).
  - Proposed fix: keep the earlier codes, `("carried_forward", *earlier codes)`. This is a one-line change with a regression test.
- **O-T12-1 · Unstable judgement on restated findings.** The same claim and the same quote (4a fbd0) gave `confirmed` / `entails` in round 1 and `contradicted` / `extraction_error` in round 2. The outcome was right in the end, but on P-2-type claims the adjudicator is not consistent.
- **O-T12-2 · A valid "not a gap" reject cannot pass.** `extraction_error` is defined as "a source quote reports what the claim says is missing". So a reject arguing that the claim is a restated finding, not a gap, always fails `self_source_only`. Failing closed is safe, but such gaps end `uncertain` at best. This is part of P-2.
- **O-T12-3 · Brief-local labels in refined claims.** In 5b 335b the critic's refinements name "S10" and then "S12", which are labels that exist only inside one brief. This is a pre-existing critic and refinement behaviour (EV-T07/T08), not an adjudicator defect. The revisions ended `uncertain`.

### 6. D-T12-1 fix: offline re-finalization of the saved runs (no model, no live call)

**Fix.** `Reconciler.finalize` keeps a resolved decision's earlier reason codes, in order, and adds `carried_forward` once, `tuple(dict.fromkeys((*codes, "carried_forward")))`. Outcome, evidence IDs, tier, retention, revision and reason are copied unchanged; only the corpus, round and stage move to the final corpus (EV-T08 rule 6, updated).

**Tests.**
- T12-21 to T12-24 pass. T12-21 (verified and provisional retains and a reject) and T12-24 (S1 end to end) fail on the code before the fix.
- T12-22 (no duplicates) and T12-23 (replay of a finalized run) also pass before the fix. They guard the merge itself.
- The EV-T08 assertions `("carried_forward",)` still hold: without adjudication a resolved decision has no earlier codes.

**Saved runs.** A saved run's `final` entry is in its ledger, so replaying it returns the codes recorded at the time; the stored runs are immutable and were not changed. To show the fix on real data without any call, a throwaway script did the following for each run:
- copied the run database to a temp file;
- served its stored Engine 5 ledger rows, read-only, to the current `Reconciler`, with only the stored `final` entry hidden;
- called `finalize` on the run's final corpus, keeping the write in memory.

The outputs are in `.local/dt121-refinalize-2026-12-12/` (one JSON per run, plus `originals-before.sha256`).

| Runs | Carried-forward retains | Old final codes | New final codes | Other decisions | Model-call rows |
| --- | --- | --- | --- | --- | --- |
| Set 2 (6 runs) | 6: 4a `d34d`, `6078`; 4b `6023`, `917e`; 5b `4800`, `ae4f` (all `verified`) | `carried_forward` | `adjudicated`, `counter_search_bounded`, `carried_forward` | 6 unchanged | unchanged in every run |
| Set 1 (6 runs) | 4: 4a `d34d`; 4b `6023`, `917e`; 5b `ae4f` (all `verified`) | `carried_forward` | `adjudicated`, `counter_search_bounded`, `carried_forward` | 8 unchanged | unchanged in every run |

- In every one of the 24 final decisions, every field other than `reason_codes` is identical to the stored one, including retention, revision, corpus, evidence and reason.
- SHA-256 hashes of every original `jobs.sqlite3` and `logs/verify.json` matched before and after.

### Reproduce (live; needs owner approval and the OmniRoute gateway)

```bash
# per job x in 2a 4a 5a 2b 4b 5b: copy the untouched DF-T9 job, then run and replay Engine 5 (adjudication is always on)
cp .local/live-dft9-$x-2026-12-12/jobs.sqlite3 .local/live-ev12-$x-2026-12-12/   # also sources/ and vectors/
python -m research_gap.verification --database .local/live-ev12-$x-2026-12-12/jobs.sqlite3 \
  --session-id <session> --job-id <job> --storage .local/live-ev12-$x-2026-12-12/sources \
  --vector-path .local/live-ev12-$x-2026-12-12/vectors > logs/verify.json
# the same command again: replay (0 new calls, identical JSON)
# set 2 used the same commands with the folder .local/live-ev12v2-$x-2026-12-12
```

The probe check and the controlled re-adjudication used throwaway scripts. Each ran on a temp copy of a run database, rebuilt the critic round from the stored proposals and that round's snapshot, and called `adjudicator.adjudicate` with the live model. They are not part of the product.

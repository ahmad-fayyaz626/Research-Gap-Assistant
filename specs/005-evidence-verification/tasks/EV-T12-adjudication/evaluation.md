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

### Reproduce (live; needs owner approval and the OmniRoute gateway)

```bash
# per job x in 2a 4a 5a 2b 4b 5b: copy the untouched DF-T9 job, then run and replay Engine 5 (adjudication is always on)
cp .local/live-dft9-$x-2026-12-12/jobs.sqlite3 .local/live-ev12-$x-2026-12-12/   # also sources/ and vectors/
python -m research_gap.verification --database .local/live-ev12-$x-2026-12-12/jobs.sqlite3 \
  --session-id <session> --job-id <job> --storage .local/live-ev12-$x-2026-12-12/sources \
  --vector-path .local/live-ev12-$x-2026-12-12/vectors > logs/verify.json
# the same command again: replay (0 new calls, identical JSON)
```

The probe check and the controlled re-adjudication used throwaway scripts. Each ran on a temp copy of a run database, rebuilt the critic round from the stored proposals and that round's snapshot, and called `adjudicator.adjudicate` with the live model. They are not part of the product.

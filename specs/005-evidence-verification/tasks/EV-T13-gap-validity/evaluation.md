# EV-T13 · Evaluation

**Test file:** `tests/verification/test_gap_validity.py`.

The tests use:
- hand-built decisions over hand-built briefs (as EV-T12's `Synthetic`);
- the `engine5-critic-v1` jobs (`Engine5Job`) with the scripted critic and adjudicator;
- the frozen `engine5-adjudication-v2` dataset.

The EV-T12 tests (`test_adjudicator.py`) keep their assertions and run under the `ev-t12` rule set, which is now pinned explicitly in their helper. So they also guard the historical semantics.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T13-1 | **v3 schema.** A reply without `gap_form`/`stated_absence`, or with an unknown form | Rejected by the strict schema → `invalid_output` → every item fails closed. A v2 reply is never accepted under `ev-t13`, and a v3 reply never under `ev-t12` |
| T13-2 | **Reported finding.** A retain whose quotes confirm the claim (`confirmed`, `entails`, direct, same scope), with `gap_form: reported_finding` | `uncertain` with `adjudication_failed`, `not_a_gap_statement`; evidence IDs kept; never `reject`. The same reply with a question asking for "future work" changes nothing |
| T13-3 | **Legitimate limitation.** The same retain with `stated_limitation`, at the abstract tier and at the verified tier | Upheld; `provisional` and `verified` retention respectively (no promotion); `adjudicated`, `counter_search_bounded` |
| T13-4 | **Unclear.** `gap_form: unclear` on an otherwise upheld retain | `uncertain`, `gap_form_unclear` |
| T13-5 | **Missing evaluation.** `missing_evaluation` without `stated_absence`; with it; and with no direct quote | `absence_not_stated` → `uncertain`; upheld; `irrelevant_evidence` → `uncertain`. The payload has no unknown-field list, and the instruction says silence and unknown fields are not absence |
| T13-6 | **Conflict.** Direct same-scope supporting quotes from 2 studies; from 2 versions of 1 study; from 2 studies where the second is `partial` or `different` scope | Upheld; `conflict_not_shown`; `conflict_not_shown` |
| T13-7 | **Rejects unchanged.** Every EV-T12 reject case under `ev-t13` with any `gap_form` (including `reported_finding` on a source-only reject) | The same outcome and codes as under `ev-t12` |
| T13-8 | **Payload and instruction.** v3 payload and instruction | The payload is identical to v2 (blind: no outcome, side, tier, stop flag, codes or raw IDs; `reviewer_note` last). The instruction defines the five forms, asks for them before the note, and says a future-work question does not make a finding a gap. In the schema, `gap_form` and `stated_absence` come before `note_stance` |
| T13-9 | **Evidence identity.** Reordered quotes, a duplicated quote, a quote moved to the other side; new evidence; a changed revision; a different cut | The first three give the same `evidence_key`; the last three give a different one |
| T13-10 | **Inconsistency.** Round 1 and round 2 adjudicate the same revision with identical evidence, and round 2's signature differs | Round 2's decision is `uncertain` with `adjudication_inconsistent` and `inconsistent_with: r1:reassess`. Both records are stored with their reasons, and round 1's record and decision are unchanged. An identical signature, new evidence or a new revision gives no flag. Under `ev-t12` there is no flag |
| T13-11 | **Rule pin.** A fresh S1 run; the pin entry; the result | Pinned `ev-t13`; `VerificationResult.rules == "ev-t13"`; the adjudications carry `rules`, `gap_form` and `evidence_key`. An explicit conflicting `rules=` on resume raises `ValueError` |
| T13-12 | **Legacy resume.** An S1 run started under `ev-t12` (the EV-T12 code path) crashes after round 1's reassessment adjudication call settled but before its round entry was written. Its `rules` entry is removed, as for a run recorded before EV-T13. It is then resumed with the current code | Detected as `ev-t12`. 0 extra adjudication calls; the same result JSON as an uninterrupted `ev-t12` run; no v3 field, no label map |
| T13-13 | **Stored rounds are not re-adjudicated.** A run interrupted after round 1's entries are stored, resumed after the adjudicator prompt changed | 0 adjudication calls for stored stages, and the stored decisions are applied |
| T13-14 | **Interrupted `ev-t13` run.** A crash inside the reassessment's adjudication call, and a crash after it settled | The resume makes at most 1 extra call (the crashed attempt), duplicates no row, and ends equal to an uninterrupted run. Replaying the finished run makes 0 calls and returns identical JSON |
| T13-15 | **Completed historical runs.** `audit replay-check` on a finished harness job, and on the 12 saved EV-T12 runs and the 7 EV-T11 runs (temp copies) | 0 call rows and 0 ledger rows added, and the original files' SHA-256 are unchanged. The returned result equals the stored one. Its JSON is identical once the EV-T13 fields are dropped. For runs stored before EV-T12, the only differences are fields added later, at their defaults |
| T13-16 | **Study-label rule.** A refine with `S3` or `E2` (labels of the call) in the claim; in the question; in the rationale only; `S1` where a quote says "S1 subunit"; `S9` when the call has 3 studies; lower-case `s3`; the same reply under `ev-t12` | `uncertain` with `invalid_refinement`, `internal_label`; the same; valid; valid; valid; valid; valid (the legacy rules have no label rule) |
| T13-17 | **Label maps.** S1 under `ev-t13`: each round entry, `RoundOutcome.labels`; a crash and resume; the replay | Each critic and adjudicator call has a map naming its `document` and `operation` (the call record), with study and version IDs. Maps are identical after resume and replay. Every `S`/`E` label in the critic text resolves through its call's map |
| T13-18 | **Namespaces and the resolver.** An Engine 4 rationale "S2"; an Engine 5 critic reason "S2"; a legacy run's reason "S2" | Signal → its basis studies; study → the map's study; `unresolved` (`no_label_map`), never guessed |
| T13-19 | **Frozen dataset.** `engine5-adjudication-v2` | Its SHA-256 matches. It holds 33 historical items (18 set 1 including the probe, 15 set 2) plus the constructed items. Provenance is given; model-generated records are kept apart from manual labels; the reviewer is marked as the AI. **(a)** The v2 verdict applied to the recorded model assessment reproduces the recorded upheld flag and codes (in-run records for set 2; the re-adjudication passes for set 1). **(b)** v3 rules on the recorded assessment plus the manual `gap_form` give the manual expected decision: the 4 reported-finding false accepts (3 in set 2, 1 in set 1) become `uncertain`; the 9 legitimate retains stay upheld with the same retention; every unsupported reject stays failed |
| T13-20 | **Budgets unchanged.** `VerificationLimits()` defaults; S1 under `ev-t13` | 16 / 8 / 2 / 2 / 2 / 4 / 6 / 18 / 600 as before. S1 makes the same number of calls as under `ev-t12`. Each round ≤ 8 calls, the run ≤ 16 |
| T13-21 | **Carry-forward intact.** T12-21 to T12-24, and S1 under `ev-t13` | Carried-forward decisions keep `adjudicated` / `counter_search_bounded` and end with `carried_forward`, once |
| T13-22 | **Audit tools.** `audit refinalize` on a finished harness job | It reports the stored final unchanged, writes nothing to the copy's ledger and changes no call rows |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_gap_validity.py" -v
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_adjudicator.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
# historical checks on the saved runs (read-only; temp copies; no model, no network)
.\.venv\Scripts\python -m research_gap.verification.audit replay-check .local\live-ev12v2-4a-2026-12-12 out.json
.\.venv\Scripts\python -m research_gap.verification.audit refinalize .local\live-ev12v2-4a-2026-12-12 out.json
```

## Pass rule

- Every T13 case passes.
- The full suite passes, with only the known model-dependent skips.
- Each historical check shows 0 added call rows and unchanged originals.

## Results

| Date | Code | Result |
| --- | --- | --- |
| 2026-12-12 | working tree on `42bf3b2` (committed as the EV-T13 commit) | **Pass.** `test_gap_validity.py`: `Ran 29 tests in 67.940s — OK`. This covers T13-1 to T13-22; T13-7 alone checks 2,880 reject and retain combinations under both rule sets. `test_adjudicator.py` (EV-T12, pinned `ev-t12`, assertions unchanged): `Ran 34 tests — OK`. Full suite: `Ran 676 tests in 389.362s — OK (skipped=4)`, i.e. 676 collected, 672 passed, 4 skipped (the pinned MiniLM/BGE model tests), 0 failed, 0 errors |
| 2026-12-12 | the same | **Historical checks** (`audit historical`, temp copies, no model, no network): 19 saved runs (7 EV-T11, 6 set 1, 6 set 2). 0 dispatches, 0 new call rows, 0 new ledger rows; 19 of 19 results equal to the stored ones. The 12 EV-T12 runs give byte-identical JSON. The 7 EV-T11 runs differ only by fields added later, at their defaults (`retention: null`, `adjudications: []`, the probe's `critic_omitted: {}`). `refinalize` on the 12 EV-T12 runs matches `.local/dt121-refinalize-2026-12-12/` on every gap. All 24 hashes in `originals-before.sha256` still match. Results: `evaluation/results/engine5-ev-t13-historical-checks.json` |
| 2026-12-12 | the same | **Defect D-T13-1, found by T13-13 and fixed.** A round resumed after its `reassess` entry was stored rebuilt its critic calls from the post-reassessment revisions, so it dispatched new, ignored critic calls. The calls are now rebuilt from the revisions the stored entry records, so they replay (task §3, rule 5) |

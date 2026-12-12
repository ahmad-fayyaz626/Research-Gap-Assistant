# EV-T01 · Evaluation

**Test file:** `tests/verification/test_contracts.py`

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T01-1 | `VerificationLimits()` defaults | The values listed in `task.md` |
| T01-2 | `VerificationLimits(max_rounds=3)`, `(max_new_studies_per_round=11)`, `(max_total_studies=46)` | Each raises `ValidationError` |
| T01-3 | Per-round sums that exceed `max_calls_per_round` (for example `max_checks_per_round=4` with 8) | `ValidationError` |
| T01-4 | `CriticItemReply` with `refine` but no `refined_claim`, and `retain` with a `refined_claim` | Both rejected |
| T01-5 | `CriticItemReply` with 2 counter queries, 3 queries, or `terms` longer than 240 characters | Rejected |
| T01-6 | Alias `X1`, or a repeated alias in one list | Rejected |
| T01-7 | The JSON schema of `CriticPlanReply` | Strict: `additionalProperties: false` throughout, every field required (as with the Engine 4 replies) |
| T01-8 | `CriticDecision` over a `Decision` with an ID on both sides, retain without support, reject without conflict | The shared `Decision` validator raises |
| T01-9 | `CriticDecision(uncertain, evidence_tier="abstract")`, `CriticDecision(retain, evidence_tier=None)`, `stops_search=True` on `refine` | Rejected |
| T01-10 | `VerificationResult` with a revision chain `rev-1 → rev-2` on the same gap | Accepted |
| T01-11 | `VerificationResult` where `rev-2` links to a revision of another gap, or to a later revision | Rejected |
| T01-12 | `VerificationResult` whose final decision is not on `final_corpus_id`, or is attached to a non-latest revision | Rejected |
| T01-13 | `status="empty"` with revisions present | Rejected |
| T01-14 | `remaining_study_slots` inconsistent with `attempted_studies` | Rejected |
| T01-15 | Round trip `model_dump(mode="json")` → `model_validate` for a full `VerificationResult` | Equal |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_contracts.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T01-1 to T01-15 pass, and the full suite passes with no new skips.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T01 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_contracts.py" -v` | 15 / 15 OK | T01-1 to T01-15, one test each (T01-3 also checks that full texts per round cannot exceed the tries per round) |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 465 tests — OK (skipped=4)` | 450 existing + 15 new; no existing test changed |

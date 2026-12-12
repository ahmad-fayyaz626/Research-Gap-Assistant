# EV-T01 · Contracts and limits

**Depends on:** EV-T00 · **Requirements:** EV-01, EV-05, EV-06, EV-B, EV-G, EV-H(3), EV-N · **Status:** Done (2026-12-12)

## Goal

Define the Engine 5 data shapes in `src/research_gap/verification/contracts.py`, so that every later task builds on validated types. This task contains no logic beyond validation.

## Inputs and outputs

- **Uses:** `CandidateRevision` and `Decision` from `research_gap/contracts.py` (unchanged), `VerificationCheck` from `gaps/contracts.py`, `Coverage` and `Source` from `discovery/contracts.py`, `StrictReply` from `understanding/strategy_contracts.py`, and `Query` length rules from `discovery/contracts.py`.
- **Creates:** the contracts in [plan.md §4](../../plan.md#4-data-contracts-verificationcontractspy). They are `VerificationLimits`, `CriticQuery`, `CriticItemReply`, `CriticPlanReply`, `CriticReassessReply`, `CriticDecision`, `RoundOutcome` and `VerificationResult`.

## Files

- New: `src/research_gap/verification/__init__.py`, `src/research_gap/verification/contracts.py`
- New: `tests/verification/__init__.py`, `tests/verification/test_contracts.py`

## Design notes

- Each model inherits `Contract` (`extra="forbid"`, frozen). Each reply model inherits `StrictReply`, so it can serve as a strict JSON schema for Luna.
- `VerificationLimits` defaults: `max_rounds=2`, `max_new_studies_per_round=10`, `max_total_studies=45`, `max_luna_calls=16`, `max_calls_per_round=8`, `max_screen_calls=2`, `max_checks_per_round=2`, `max_full_text_per_round=2`, `max_full_text_tries_per_round=4`, `max_queries_per_round=6`, `max_provider_calls_per_round=18`, `max_seconds=600`.
- `VerificationLimits` validation:
  - `max_rounds ≤ 2`, `max_new_studies_per_round ≤ 10` and `max_total_studies ≤ 45`. These are architecture caps, so the limits may lower them but never raise them.
  - `1 + max_screen_calls + 2 * max_checks_per_round + 1 ≤ max_calls_per_round`.
  - `max_full_text_per_round ≤ max_full_text_tries_per_round` (added while building).
  - `max_calls_per_round * max_rounds ≥ max_luna_calls` is **not** required. The total cap wins.
- `CriticItemReply`:
  - `outcome ∈ {retain, refine, reject, uncertain, search}`.
  - The `refined_*` fields are present exactly when the outcome is `refine`.
  - `queries` has at most 2 items, of which at most 1 is a counter query and at most 1 a supporting query.
  - Each `terms` value is at most 240 characters.
  - The aliases match `^E\d+$`. A list may not repeat an alias. Whether an alias is on both sides is checked later, in EV-T07, because the model may make that mistake.
- `CriticDecision` wraps the shared `Decision`, so the shared rules (disjoint sides, retain needs support, reject needs conflict) are enforced unchanged. Its own rules:
  - `evidence_tier is None` exactly when the outcome is `uncertain`.
  - `stops_search` may be true only for `reject` or `retain`.
- `VerificationResult` validation:
  - Revision IDs are unique.
  - Every `previous_revision_id` links to an **earlier** revision with the same `gap_id`.
  - Every decision names a known revision.
  - `final` has one entry per gap. It is attached to that gap's latest revision and carries `corpus_id == final_corpus_id`.
  - Status `empty` means there are no revisions and no rounds.
  - `remaining_study_slots == 45 − attempted_studies`, and the value is at least 0.

## Out of scope

Persistence (EV-T03), model calls (EV-T07), any change to `research_gap/contracts.py`.

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes.
- [x] The full offline suite passes.
- [x] `evaluation.md` results are filled in, and the status is set in `tasks.md`.

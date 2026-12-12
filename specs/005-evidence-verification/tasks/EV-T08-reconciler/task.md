# EV-T08 · Revision chain and reconciler

**Depends on:** EV-T07 · **Requirements:** EV-04, EV-06, EV-07, EV-08, EV-H(4), EV-N · **Status:** Done (2026-12-12)

## Goal

Keep the per-gap state across rounds:

- apply validated critic decisions;
- turn `refine` into a new revision that must be checked again;
- reassess **every** active revision whenever the corpus advances;
- decide which gaps keep searching;
- at the end, give every gap's latest revision exactly one final decision on `final_corpus_id`.

## State

`ReconcilerState` is rebuilt from the ledger on every start. It is never held only in memory. It holds:

- `revisions` (all, in creation order);
- `decisions` (all `CriticDecision`s);
- `active` (gap ID → latest revision ID that still needs work);
- `resolved` (gap ID → the decision that stopped the search);
- `searched` (revision ID → whether it was counter-searched with a page).

## Rules

1. **Start.** Every first revision from the `GapDiscoveryResult` is active. No decision is copied from Engine 4.
2. **Apply a plan decision (before the search).**
   - A `search` item is recorded as `CriticDecision(uncertain, stage="plan", reason_codes=("needs_search",))` on the current corpus. This is the EV-02 assessment against existing evidence; on `edge-latency-v1` it is the `uncertain` decision on `starting-v1`. It may carry the supporting IDs the model cited.
   - A `reject` resolves the gap: it gets no search this round or later.
   - A `refine` records `Decision(refine)` on the old revision and creates the new revision (rule 4). The new revision **is** searched in this round, using the plan's queries for that gap. If none were given, it gets one counter query built from the refined question (`terms` = its keyword form, through `discovery.planner.keyword_terms`).
3. **Apply a reassess decision (after the corpus advanced).** Every active revision gets a decision on the round's final corpus, including revisions whose own search found nothing. This is the cross-candidate rule, EV-04.
   - `reject` resolves the gap.
   - `retain` with `stops_search` resolves it.
   - `retain` without `stops_search` and `uncertain` keep the gap active.
   - `refine` records the decision and creates a new active revision.
4. **Refinement (EV-06).**
   - The new revision is `CandidateRevision(id=stable_key("revision", gap_id, claim, rationale, question, previous_id), gap_id=same, previous_revision_id=old.id, corpus_id=current corpus, claim, rationale, question, evidence_ids=the mapped supporting IDs)`.
   - The new revision **starts with no decision**. The old revision's decision is never copied or inherited.
5. **Next round.** Round 2 opens only if `active` is non-empty, `round < max_rounds`, at least 1 study slot remains or an active revision has never been searched, and `remaining calls ≥ 2` (plan + reassess).
6. **Finalize.** For each gap:
   - if its latest revision has a decision on `final_corpus_id`, that decision is final;
   - if its latest revision was created in the last reassessment (a late refine), it gets `uncertain` / `refined_without_recheck`;
   - otherwise it gets `uncertain` with `budget_exhausted`, `search_outage` (no page in any round) or `not_reached`.
   - A gap resolved in round 1 is **re-stamped** on `final_corpus_id`. Its decision is copied with the same outcome, evidence, tier and retention, stage `finalize`. It keeps its earlier reason codes in their order (for example `brief_truncated`, `adjudicated`, `counter_search_bounded`) and adds `carried_forward` once at the end (EV-T12 defect D-T12-1; before the fix the earlier codes were replaced). This is allowed because the evidence IDs still resolve in the superset corpus (EV-05 is checked again). It does not violate EV-06, because the revision is unchanged.
7. **Persistence.** Each reassessment's new revisions and decisions are written with one `put_many` (`round:<r>:reassess`). Each finalization is written with one `put_many` (`final`). Replaying a write is a no-op.

## Files

- New: `src/research_gap/verification/reconciler.py`
- New: `tests/verification/test_reconciler.py`

## Out of scope

Calling the model or the providers. The reconciler is pure logic plus ledger writes, and takes validated decisions as input.

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [x] `evaluation.md` and `tasks.md` are updated.

**As built.**
- `Reconciler(ledger, starting(gaps))` takes the first revision of each gap in the `GapDiscoveryResult` order. It rebuilds `ReconcilerState` from the ledger: `revisions`, `decisions`, `active`, `resolved`, `searched`, `created` (refined revision → round and stage), `final`, `queries` and `gap_order`.
- Ledger entries under `@verification`. Each is written once, and the first stored payload wins:
  - `round:<r>:plan` holds the plan decisions, the refined revisions and the round's queries;
  - `round:<r>:searched` holds the search's `counter_searched` (`mark_searched(round, ids)`);
  - `round:<r>:reassess` holds the decisions and the refined revisions;
  - `final` holds the decisions added by finalization and the final map.
- `apply_plan` and `apply_reassess` refuse a critic round that does not judge exactly the active revisions, that mixes corpora, or that belongs to another round.
  - A plan refinement's queries are pointed at the new revision. Without a counter query, `keyword_query` builds one from the refined question (`discovery.planner.keyword_terms`, cut to 160 characters).
- `next_round(round, *, max_rounds, slots, remaining_calls)` is rule 5.
- `finalize(final_data, *, last_round, stop_reason)` is rule 6.
  - The latest revision's last decision on the final corpus wins. A plan `needs_search` decision is not a final assessment.
  - A resolved gap is re-stamped after its evidence IDs are checked again in `final_data`: its codes become the earlier codes plus `carried_forward`, with no duplicate. If they do not resolve, nothing is written.
  - When the run stopped early, a gap that is still active and whose final decision is `uncertain` gets a finalize-stage copy that adds the stop's code. The code is `budget_exhausted` for the budget stops, and `not_reached` for `rounds_limit` (`--rounds 1`) or `provider_quota`. After a natural end (`max_rounds`, `all_resolved`), nothing is added.
  - Otherwise, in this order: `refined_without_recheck` (created in a reassessment and never judged), `budget_exhausted` (stop reason `budget_exhausted`, `call_cap`, `study_cap` or `time_limit`), `search_outage` (never counter-searched with a page), else `not_reached`.

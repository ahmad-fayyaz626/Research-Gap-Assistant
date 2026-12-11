# Engine 4 — implementation tasks

**Status (2026-12-12):** GD-T01 to GD-T06 are done and tested offline. Live runs 8, 11 and 12 returned supported gaps. The planned SQLite tables were replaced by the shared Engine 2 ledger; there is no schema migration. See [plan.md](plan.md).

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification (as built) |
| --- | --- | --- | --- |
| GD-T01 · Contracts and storage | Engine 3 (`RC-T01`) | `gaps/contracts.py`: `GapSignal`, `GapMetadata`, `CandidateGapBundle` wrapping `CandidateRevision`, and `GapDiscoveryResult` with its cap of 5. Storage goes through `StrategyStore` (strategy `gap_discovery`), not new tables. | `tests/test_gap_discovery.py` |
| GD-T02 · Grounded signal extractor | GD-T01, RC-T06 | Extract limitation, conflict and corroborated missing-evaluation signals from the `ComparisonSnapshot`. `unreported`, `insufficient_evidence` and `unavailable` cells alone yield zero signals. | `test_unknown_cells_alone_produce_no_signal_and_no_call`, `test_grounded_single_study_limitation_matches_gap_v1` |
| GD-T03 · Two-step grounding validator | GD-T01 | Signal identity, scope wording, attribution and duplicates (step 1), then claim support (step 2). Ranking is deterministic and capped at 5. | `test_two_step_grounding_keeps_only_the_valid_sibling`, `test_universal_wording_and_borrowed_attribution_are_handled`, `test_candidates_are_ranked_by_strength_and_capped_at_five` |
| GD-T04 · Reasoner calls and fallback | GD-T01, GD-T02 | Structured calls with untrusted-text wrapping, write-ahead accounting and labelled `signal_fallback`. | `test_model_outage_falls_back_to_labelled_signal_candidates_and_replays`, `test_fallback_can_be_refused_and_the_call_cap_is_respected` |
| GD-T05 · Bounded enrichment and replay | GD-T02–T04 | The limitations read through the on-demand reader within the call cap. Crash recovery keeps settled attempts and candidates without duplicates. | `test_limitations_are_read_from_full_text_within_the_call_cap`, `test_interrupted_call_resumes_without_duplicate_candidates` |
| GD-T06 · Engine 3 → Engine 4 handoff | GD-T05 | `edge-latency-v1` (`starting-v1`) runs through Engine 3 and Engine 4 and yields validated first `CandidateRevision`s. | `test_grounded_single_study_limitation_matches_gap_v1`; Engine 5 consumption is checked when EV-T01 starts |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| GD-01, GD-05 · ceiling of 5 and qualitative strength | GD-T01, GD-T03, GD-T06 |
| GD-02 · Grounded signals and the empty/unknown cell guard | GD-T02, GD-T03 |
| GD-03, GD-04 · Author vs inference attribution and corpus scoping | GD-T02, GD-T04, GD-T06 |
| GD-06, GD-07 · Two-step grounding, budget reservations, fallback and replay | GD-T03, GD-T04, GD-T05 |

Milestone 6b is closed offline. What remains is Engine 5's acceptance of these revisions, which is checked under EV-T01.

# Engine 4 — implementation tasks

**Status (2026-12-11):**

- GD-T01 to GD-T04 and GD-T06 are implemented and tested offline (`tests/test_gap_discovery.py`).
- GD-T05: persistence, replay and the bounded enrichment (a limitations read of full-text studies through Engine 2's on-demand reader; see [plan.md](plan.md)) are done.
- The new SQLite tables were replaced by the shared ledger; see [plan.md](plan.md).

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| GD-T01 · Contracts & SQLite tables | Engine 3 (`RC-T01`) | Define `gaps/contracts.py` (`GapSignal`, `GapMetadata`, `CandidateGapBundle` wrapping `CandidateRevision`, `GapDiscoveryResult` with `<= 5` cap) and additive `gap_runs`, `gap_candidates`, `gap_attempts` tables. | `test_contracts.py`, `test_gaps_engine.py` |
| GD-T02 · Grounded signal extractor | GD-T01, RC-T06 | Extract limitation, conflict, and corroborated missing-evaluation signals from `ComparisonSnapshot`. Prove `unreported`/`insufficient_evidence`/`unavailable` cells alone yield zero signals. | `test_signals.py` |
| GD-T03 · Two-step grounding validator | GD-T01 | Verify corpus membership, session isolation, unknown-field exclusion, and claim-rationale support checks; confirm deterministic `<= 5` ranking and tie-breaking. | `test_validator.py` |
| GD-T04 · Reasoner adapter & deterministic fallback | GD-T01, GD-T02 | Implement `GapReasoner` structured interface with untrusted-text wrapping, prompt-injection resistance, write-ahead token accounting, and labelled `signal_fallback`. | `test_reasoner.py` |
| GD-T05 · Bounded RAG enrichment & replay | GD-T02–T04 | Connect optional corpus-scoped `PassageRetriever` enrichment and atomic SQLite persistence; verify crash recovery preserves settled attempts and candidates without duplicates. | `test_gaps_engine.py` |
| GD-T06 · Engine 3 → Engine 4 → Engine 5 handoff fixture | GD-T05 | Run `edge-latency-v1` (`starting-v1`) end-to-end through Engine 3 and Engine 4, outputting validated `CandidateRevision`s accepted directly by Engine 5. | `test_gaps_engine.py` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| GD-01, GD-05 · `<= 5` candidate ceiling & qualitative strength | GD-T01, GD-T03, GD-T06 |
| GD-02 · Grounded signals & empty/unknown cell guard | GD-T02, GD-T03 |
| GD-03, GD-04 · Author vs inference attribution & corpus scoping | GD-T02, GD-T04, GD-T06 |
| GD-06, GD-07 · Two-step grounding, budget reservations, fallback & replay | GD-T03, GD-T04, GD-T05 |

Close Milestone 6b after offline tests, schema migration checks, and Engine 5 handoff verification pass and are recorded in [verification.md](verification.md).

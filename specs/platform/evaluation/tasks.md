# Controlled Evaluation — implementation tasks

**Status:** Proposed. Implementation has not started.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| EX-T01 · Frozen evaluation contracts & adapters | Milestones 1–7 | Define `evaluation/contracts.py`, `FrozenProviderAdapter`, and `FrozenDocumentFetcher` plus outbound-network isolation guard; test pagination, partial outages, and document retrieval offline. | `test_frozen.py` |
| EX-T02 · Four baseline runners & control guard | EX-T01 | Implement `basic_llm`, `standard_rag`, `fixed_sequential`, and `adaptive_agentic` runners sharing one `Model` interface; enforce `ControlMismatchError` if configs diverge between fixed and adaptive runs. | `test_baselines.py` |
| EX-T03 · Automated scorer & blind review exporter | EX-T02 | Compute citation span resolution, fallback recovery completeness, latency, calls, tokens, cost, and `uncertain` rates with full denominators; export randomized `BlindReviewPacket` files. | `test_scorer.py` |
| EX-T04 · Real-paper frozen suite & pilot calibration | EX-T01–T03, Milestone 1 rubric | Freeze multi-topic real-paper evaluation dataset with pre-labeled passages and counterexamples in `evaluation/datasets/`; run pilot calibration to lock `GlobalLimits` defaults. | `verification.md` |
| EX-T05 · Final 4-system experiment & team review | EX-T04, Milestone 8 | Execute all 4 systems under matched controls, collect independent team rubric ratings, unblind results, and publish final comparison + limitations in `evaluation/results/`. | `verification.md` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| EX-01, EX-02, EX-03 · Matched controls, 4 systems & frozen isolation | EX-T01, EX-T02 |
| EX-04 · Pilot calibration of defaults | EX-T04 |
| EX-05, EX-06, EX-07 · Automated/human metrics, full denominators & provenance | EX-T03, EX-T04, EX-T05 |

Close Milestone 9 after offline harness tests pass, pilot calibration and final 4-system results are archived in `evaluation/results/`, and limitations are documented in [verification.md](verification.md).

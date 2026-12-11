# Decision-first fast path — tasks

**Status:** Phase 0 and Phase 1 complete. Phases 2–5 in progress.

| Task | Depends on | Pass condition |
| --- | --- | --- |
| DF-T0 · Measure | — | Concurrency and reply format measured live and recorded in [spec.md](spec.md). Done 2026-12-11. |
| DF-T1 · Documents | DF-T0 | Architecture, roadmap and specs 002–004 describe the decision-first path. Done 2026-12-11. |
| DF-T2 · Engine 2 | DF-T1 | Sentence-reference screening, ranked subset, bounded concurrency and decisive acquisition pass offline tests, including replay of v1/v2 screening runs, a pacing test showing at most six dispatches in 62 s, and a quota stop. The full suite stays green apart from the two known `discovery.test_omniroute` errors. |
| DF-T3 · Engine 3 | DF-T2 | `abstract_stated` cells and abstract edges are produced only from resolved spans and never reach labels, counts, conflicts or established gaps. `-v2` datasets frozen before the code. The evaluation harness passes all gates on `-v2`; `-v1` results remain reproducible at their commit. |
| DF-T4 · Engine 4 (done, 14 offline tests) | DF-T3 | Validator rejects every seeded bad proposal. Verdict rules are exercised offline for not novel (abstract and verified), tentative and established gaps, and insufficient evidence. Replay makes zero calls. |
| DF-T5 · Runner and live acceptance (runner done offline; live run pending approval) | DF-T4 | One command produces a decision from a completed discovery job. A live run on a public topic meets the budget targets, recorded in [verification.md](verification.md). |

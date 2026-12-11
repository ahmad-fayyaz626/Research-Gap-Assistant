# Decision-first fast path — tasks

**Status (2026-12-12):** DF-T0 to DF-T8 are done. DF-T9 is in progress and DF-T10 is open. 450 offline tests pass (4 skipped).

| Task | Depends on | Pass condition | Status |
| --- | --- | --- | --- |
| DF-T0 · Measure | — | Concurrency and reply format measured live and recorded in [spec.md](spec.md). | Done 2026-12-11 |
| DF-T1 · Documents | DF-T0 | Architecture, roadmap and specs 002–004 describe the decision-first path. | Done 2026-12-11 |
| DF-T2 · Engine 2 | DF-T1 | Sentence-reference screening, ranked subset, bounded concurrency and decisive acquisition pass offline tests. These include replay of v1/v2 screening runs, a pacing test showing at most six dispatches in 62 s, and a quota stop. | Done |
| DF-T3 · Engine 3 | DF-T2 | `abstract_stated` cells and abstract edges come only from resolved spans and never reach labels, counts, conflicts or established gaps. `-v2` datasets were frozen before the code. The harness passes all gates on `-v2`. | Done |
| DF-T4 · Engine 4 decision | DF-T3 | The validator rejects every seeded bad proposal. Verdict rules are exercised offline for not novel (abstract and verified), tentative and established gaps, and insufficient evidence. Replay makes zero calls. | Done |
| DF-T5 · Runner and live acceptance | DF-T4 | One command produces a decision from a completed discovery job. A live run on a public topic meets the budget targets. | Done: live runs 4–12 in [verification.md](verification.md) |
| DF-T6 · Literature gaps (DF-09) | DF-T5 | GD-01 to GD-07 acceptance cases pass offline. A live run returns supported gaps after the verdict. Replay makes zero calls. | Done: runs 8, 11 and 12 returned 2, 2 and 1 supported gaps |
| DF-T7 · Call reserve and brief fit | DF-T6 | Checks never spend the 8 reserved calls. A brief that would exceed the context is shortened, never truncated by item. arXiv backs off after a 429. | Done 2026-12-12 (run 12: 16 of 18 calls, 251 s) |
| DF-T8 · A check must answer its question | DF-T7 | A targeted check confirms a counterexample or candidate only when its fully supported claim answers the check's question, not a narrower one (live run 12). One batched judgement call compares each claim with its question. A narrower, contradicting or off-topic claim stays a verified Engine 3 claim but confirms nothing. Offline tests cover a confirming, a narrower and a contradicting claim, and a failed judgement. | Done 2026-12-12 (approved by the owner). Replay of run 12 judged its check `partly`, so the verdict is now abstract tier |
| DF-T9 · Stability and timing | DF-T7 | Live runs: 5 different public ideas, each run twice, in new databases. Record verdict agreement per idea, 95th-percentile time, calls per stage, full-text success and every stage failure. The acceptance target is 6 minutes at the 95th percentile and at most 18 calls. | In progress. Live calls approved by the owner on 2026-12-12 (about 10 runs, about 1 hour) |
| DF-T10 · arXiv resilience | DF-T9 | If DF-T9 shows the RD-12 lookup still failing, add one later retry before discovery publishes the shortlist, within the provider budget and time limit, and record each outcome. | Open. Act only on DF-T9 evidence |

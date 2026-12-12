# EV-T11 · Evaluation

## Targets

| Metric | Target | Source |
| --- | --- | --- |
| Luna calls per round | ≤ 8 | Ledger (`calls_used` per round) |
| Luna calls per run | ≤ 16 | Ledger |
| Wall time for 2 rounds | about 8 minutes (95th percentile ≤ 10 min) | Progress lines |
| Replay calls | 0 | Second invocation |
| Study cap | ≤ 10 new per round, ≤ 45 total | `study_attempts` |
| Outage honesty | Any failed provider shows in coverage; no `retain` without a counter-search page | `RoundOutcome.coverage`, decisions |
| Audit | Every checked `reject` / `retain` quote supports the decision for the exact cited version | Manual audit table |

## Run log

| Run | Date | Idea (public) | Fast-path verdict | Rounds | Calls (r1 / r2 / total) | Wall time | New attempted / analysed | Full texts | Checks (verified) | Final outcomes (gap → outcome, tier) | Replay calls | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| probe | 2026-12-12 | 4 GNN money laundering, Bitcoin (new job, full pipeline) | `not_novel`, 2 gaps | 2 | 6 / 5 / 11 | 356 s (discovery 65 s, fast path 186 s before it) | 20 / 20 | 0 reported (4 obtained, all parsed `partial`; see fix 2) | 4 (0) | reject (abstract, carried forward); uncertain (`critic_unavailable`, `context_limit`) | 0 (identical JSON, 12 s) | Engine 5 at `ec7c6d2`. arXiv `partial` (timeout) in round 1, `failed` (429, timeout) in round 2, so status `partial`. The round-2 reassessment was refused as `context_limit` (fix 3) |
| 2a | 2026-12-12 | 2 RAG over scientific papers (copy of DF-T9 2a) | `not_novel`, 1 gap | 1 (`all_resolved`) | 6 / – / 6 | 124 s | 10 / 10 | 2 | 2 (0) | retain (verified) | 0 (identical, 3 s) | Engine 5 at `4e187b3` from here on. All sources complete |
| 4a | 2026-12-12 | 4 GNN money laundering (copy of DF-T9 4a) | `not_novel`, 3 gaps | 2 (`max_rounds`) | 6 / 6 / 12 | 230 s | 20 / 20 | 4 | 4 (0) | retain (verified, carried forward) ×2; retain (abstract, `brief_truncated`) | 0 (identical, 2 s) | 45 attempted, 0 slots left. The fit rung was used in the round-2 reassessment |
| 5a | 2026-12-12 | 5 Federated DP chest X-ray (copy of DF-T9 5a) | `not_novel`, 1 gap | 2 (`max_rounds`) | 6 / 5 / 11 | 283 s | 20 / 20 | 3 | 3 (0) | retain (abstract, `brief_truncated`) | 0 (identical, 2 s) | 45 attempted |
| 2b | 2026-12-12 | 2 RAG over scientific papers (copy of DF-T9 2b) | `not_novel`, 1 gap | 1 (`all_resolved`) | 6 / – / 6 | 115 s | 10 / 10 | 2 | 2 (0) | retain (verified) | 0 (identical, 2 s) | Same gap and outcome as 2a (PaperQA assumes the retrieved papers are correct) |
| 4b | 2026-12-12 | 4 GNN money laundering (copy of DF-T9 4b) | `not_novel`, 3 gaps | 2 (`max_rounds`) | 6 / 6 / 12 | 298 s | 20 / 19 | 4 | 4 (0) | retain (verified, carried forward) ×2; retain (abstract, `brief_truncated`) | 0 (identical, 3 s) | Same outcome pattern as 4a |
| 5b | 2026-12-12 | 5 Federated DP chest X-ray (copy of DF-T9 5b) | `not_novel`, 3 gaps | 2 (`max_rounds`) | 6 / 6 / 12 | 270 s | 19 / 18 | 4 | 4 (0) | retain (verified, `brief_truncated`); retain (verified, carried forward); uncertain (`refined_without_recheck`) | 0 (identical, 3 s) | 44 attempted. A round-2 refine is not rechecked (EV-06) |

- **Setup.** The probe was a new job in `.local/live-ev-probe-2026-12-12`. The stability runs used copies of the DF-T9 jobs `.local/live-dft9-{2,4,5}{a,b}-2026-12-12` in `.local/live-ev-<run>-2026-12-12`, so the fast-path results are the recorded DF-T9 ones. The originals were not touched. The ideas were 2, 4 and 5, whose DF-T9 verdicts were stable. All use the included Luna route (`billing_mode` `included_plan`), with every `.env` key set (values not read).
- **Fixes found by the probe** (each spec, then test, then code, before the stability runs):
  1. `ec7c6d2`: `load_fast_path` refused every live job, because a live gaps stage rebuilds the snapshot after its limitation reads (T03-12).
  2. `4e187b3`: partially parsed full texts were not reported as full texts (T06-15).
  3. `4e187b3`: a round-2 brief with 20 critic studies cannot fit by quote cuts. Studies are now left out by priority, the omission is reported and marked `brief_truncated` (T07-21, T07-22, T09-19).
  Two run attempts failed before any Engine 5 write because the batch script passed a job ID ending in a carriage return. That was a script error, not an Engine 5 error; the CLI answered `{"error": "unknown session and job"}`.
- **Totals over the 7 runs.**
  - Calls: at most **6 a round** and **12 a run**.
  - Wall time: 115–356 s, median 270 s. The maximum, 356 s, is the probe, with arXiv backoff.
  - 14 final decisions:
    - retain: 11 (8 verified, 3 abstract);
    - reject: 1 (abstract);
    - uncertain: 2 (the probe's `context_limit`, before fix 3, and 5b's `refined_without_recheck`).
  - No decision ends as `refine`: a refinement becomes a new revision that is rechecked.
- **Checks never verified anything.** 23 full-text checks, all `unresolved` (`iteration_limit` after the read call) or `evidence_found_unverified`. In the audited runs, every verified decision cites a passage verified by the fast path's limitation reads. The checks used 2 calls per round in every round.

## Audit table

| Run | Gap | Outcome | Cited study / version | Quote supports the decision? | Reviewer (human or AI self-review) |
| --- | --- | --- | --- | --- | --- |
| probe | `9db9…` (synthetic-subgraph design variations) | reject (abstract) | *LLM-Guided Subgraph Synthesis for Bitcoin Money Laundering Detection*, `openalex:W7166807604`, 3 abstract spans (chars 367–1105) | **No.** The quotes are verbatim and from the cited version. But they say augmentation helps some models and that "careful design" matters, and nothing about controlled design variations. The critic's own reason says the evidence "does not report controlled comparisons among design variations". The cited study is the gap's own basis study | AI self-review |
| 2a | `8ac4…` (PaperQA assumes retrieved papers are correct) | retain (verified) | *PaperQA*, `arxiv:2312.07559v2`, full-text passage p. 9, chars 0–409 | Yes: "We have an underlying assumption … that the information in the underlying papers is correct … journal name and citation count … are not faithful indicators of quality" | AI self-review |
| 4a | `d34d…` (edge direction not modelled) | retain (verified) | *Bitcoin Money Laundering Detection via Subgraph Contrastive Learning*, `openalex:W4392234433`, p. 21, chars 0–772 | Yes: "does not adequately consider the direction of edges … we plan to develop a directed network model" | AI self-review |
| 4a | `6078…` (evolving topology not used) | retain (verified) | Same passage | Yes: "the topology of the Bitcoin transaction network evolves … construct a dynamic graph neural network model" | AI self-review |
| 4a | `fbd0…` (unknown-service performance lower) | retain (abstract, `brief_truncated`) | *Characterizing and Detecting Money Laundering Activities on the Bitcoin Network*, `openalex:W2998369447`, abstract chars 1328–1488 | Yes: "The classifier performance dropped compared to binary classification" | AI self-review |

- **Result.** 4 of 5 audited decisions are supported by the exact cited version. All 5 citations resolve to the cited study version, location and offsets.
- **Limitation (not fixed; needs an owner decision).** The EV-05 validator checks identity, tier, corpus membership and the search rules, but not that the quotes settle the decision. The probe's reject passed every rule while its own reason argued the gap stands. A judgement step like DF-T8 for `reject`/`retain`, or a rule against rejecting a gap only with its own basis study, would change the evidence policy, so it is proposed, not built.
- **Observation.** The retained gaps restate limitations the authors report, so "retain" mostly means "the counter search found nothing against it". Most retains carry the fast path's verified limitation passage.

## EV-C decision

| Date | Numbers kept or changed | Evidence | Approved by |
| --- | --- | --- | --- |
| 2026-12-12 | **Kept**: 16 calls a run, 8 a round, 2 screening calls, 2 checks, 2 full texts and 4 tries a round, 600 s cap | Max 6 calls a round and 12 a run. Max wall time 356 s for 2 rounds (probe, with arXiv 429 backoff), 298 s otherwise. Under the protocol's keep rule (≤ 8 calls a round, ≤ about 8 minutes) | Rule from the approved protocol; the owner approved the live runs on 2026-12-12. Note for the owner: the checks verified nothing in 23 tries, so their 2 calls a round are the obvious budget to revisit |

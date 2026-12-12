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
| probe | | | | | | | | | | | | |
| 1a | | | | | | | | | | | | |
| 1b | | | | | | | | | | | | |
| 2a | | | | | | | | | | | | |
| 2b | | | | | | | | | | | | |
| 3a | | | | | | | | | | | | |
| 3b | | | | | | | | | | | | |

## Audit table

| Run | Gap | Outcome | Cited study / version | Quote supports the decision? | Reviewer (human or AI self-review) |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

## EV-C decision

| Date | Numbers kept or changed | Evidence | Approved by |
| --- | --- | --- | --- |
| | | | |

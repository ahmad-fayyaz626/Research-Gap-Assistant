# EV-T10 · Crash replay and offline acceptance

**Depends on:** EV-T09 · **Requirements:** EV-01 to EV-09 (acceptance), checks EV-V01 to EV-V05 · **Status:** Not started

## Goal

Prove two things offline, on the real entry point (`run_verification` and the CLI `main`):

1. Engine 5 survives a crash at **every** stage boundary without duplicating study slots, revisions, decisions or budget charges.
2. All the spec's acceptance cases hold on `engine5-critic-v1` and `edge-latency-v1`.

## Interruption matrix

Simulate a crash by raising a `SimulatedCrash` from a patched function at the point listed below. Then run the same command again with a fresh process state (new objects, the same database and directories).

| Point | Crash raised | Must hold after the resume |
| --- | --- | --- |
| P1 | Inside the plan call, after reserving and before settling | The pending row counts as unresolved. A retry happens only within `attempts`. The total stays ≤ 16 |
| P2 | After the plan is stored, before the search | The plan is replayed (0 calls) |
| P3 | In the middle of a provider search (row reserved, not settled) | The interrupted attempt counts. One retry. Coverage is honest |
| P4 | After the selection is stored, before admission | The same selection. Admission happens exactly once per study |
| P5 | After admitting 5 of 10 studies | All 10 are admitted once. `study_attempts` is +10, not more |
| P6 | Between the two screening batches | The settled batch is replayed. The other is retried within the cap |
| P7 | After commit, before indexing | Indexing completes. The corpus ID is the same as in an uninterrupted run |
| P8 | During a check (read settled, verify pending) | The check resumes within its 2 calls. No third call |
| P9 | After the reassess reply settles, before `put_many` | The reply is replayed (0 calls). The revisions and decisions are written once |
| P10 | After round 1's outcome, before round 2's plan | Round 2 runs normally. Round 1 is untouched |
| P11 | During finalize | The final decisions are written once, and the result is stored once |

**For each point**, compare the resumed run with an uninterrupted run of the same scenario. They must have the same final outcomes, tiers, revision IDs, `final_corpus_id` and `attempted_studies`. The model calls must be ≤ the uninterrupted count + 1 (at most the one unresolved call) and ≤ 16. There must be no duplicate rows in `study_attempts`, `source_documents` or the verification plans.

## Acceptance runs

| Check | Run | Must hold |
| --- | --- | --- |
| EV-V01 · Four outcomes | S1, plus the `edge-latency-v1` trace | All 4 outcomes occur in S1. `gap-v1` goes `uncertain` on `starting-v1`, then `reject` on `expanded-v2`, citing `known-counterexample` |
| EV-V02 · Refinement recheck | S1 (G3), S6 | `rev-2` links to `rev-1` and is freshly assessed. In S6 it is `uncertain` (`refined_without_recheck`) |
| EV-V03 · Cross-candidate | S1 (G5) | G5 flips through N1, which G1's query found |
| EV-V04 · Limits and early stop | S2, S3, S4 | No round 2 queries for the resolved gaps. Existing hits use 0 slots. ≤ 10 per round, ≤ 45 in total, ≤ 2 rounds |
| EV-V05 · Outage and replay | S5, plus the interruption matrix | No `retain` under an outage. Every P1–P11 property holds |
| EV-05 audit | All the runs above | Every emitted `Decision` and `CandidateRevision` passes `contracts.py`. Every evidence ID resolves in its `corpus_id`. Every decision corpus contains its revision's documents |

## Files

- New: `tests/verification/test_replay.py`, `tests/verification/test_acceptance.py`
- Edit: [verification.md](../../verification.md) (record EV-V01 to EV-V05)

## Done when

- [ ] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [ ] `verification.md` records the commit, the commands and the pass counts.

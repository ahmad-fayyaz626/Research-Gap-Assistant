# EV-T10 · Crash replay and offline acceptance

**Depends on:** EV-T09 · **Requirements:** EV-01 to EV-09 (acceptance), checks EV-V01 to EV-V05 · **Status:** Done (2026-12-12)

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

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [x] `verification.md` records the commit, the commands and the pass counts.

**As built.**
- **Crash and resume.**
  - `Crash` is a `BaseException`, so no `except Exception` swallows it. Each test crashes one run of a job with fixed IDs.
  - It then resumes with fresh objects on the same database and directories (`Engine5Job.reopen`) and replays once more, expecting 0 calls and identical JSON.
  - Cross-job comparison needs identical document IDs, so the test PDFs are cached per process (`pdf_bytes`). A new PDF carries its creation time.
- **The crash points:**
  - P1: the model hook, inside the plan call;
  - P2: `CriticSearch.run`;
  - P3: a provider `before` hook;
  - P4: `ingest_round`;
  - P5: the sixth `AcquisitionRepository.admit`;
  - P6: the second screening call;
  - P7: `PassageIndex.index`;
  - P8: the first verify call;
  - P9: `Reconciler.apply_reassess`;
  - P10: `Reconciler.next_round`;
  - P11: after `Reconciler.finalize` wrote the final decisions.
- **Findings recorded as tested behaviour:**
  - **P3:** coverage stays honest. The source whose attempt was interrupted is `partial` after the resume, although its retry succeeded. The run's status is therefore `partial`, while its decisions equal the uninterrupted run.
  - **P6:** an unresolved call counts as charged. With the default 2 screening calls per round, the crashed batch cannot be retried. Its studies are attempted but not analysed, and the test pins this. The equality test runs with 3 screening calls, where the batch is retried.
  - **P8:** a crash on the check's second call (verify) uses the check's last call. The resumed check makes no third call and ends `evidence_found_unverified`. The final outcome therefore legitimately differs from the uninterrupted run: G1 is not rejected without its verified citation.
- **Acceptance tests.**
  - The acceptance runs use `run_verification`. S1 also runs through the CLI `main`, which replays the same JSON.
  - The `edge-latency-v1` trace runs through the real validator and reconciler, since that dataset is not a seeded job.
  - `ScriptedCritic` infers the script round from the payload's revisions, because a resumed run replays earlier calls without a call. It searches every study with a given title, because S3's X is a title-only twin of F.
- **Workflow change made here:** the status is `partial` when any round has a provider with `failed` or `partial` coverage (EV-08). An outage is never reported as `complete`.

# EV-T11 · Live probe and fixing EV-C

**Depends on:** EV-T10, **owner approval for live calls** · **Requirements:** EV-C (fix the numbers), EV-A, EV-08 (real outages) · **Status:** Done (2026-12-12)

## Goal

Measure Engine 5 on real providers and the included Luna route, fix the EV-C budget values from the data, and close Milestone 7. A live run is a **demonstration**, never an experimental result (AGENTS.md).

## Protocol

1. **Preconditions.**
   - EV-T10 has passed.
   - OmniRoute lists `chatgpt/gpt-6-luna`.
   - `.env` has the keys set. Report only whether each is set, never its value.
   - `billing_mode` is `included_plan`.
   - The owner has approved the run.
   - Topics are public only.
2. **Probe (1 job).** Use a new folder `.local/live-ev-probe-<date>/`. Submit, then run discovery, then `python -m research_gap.gaps`, then `python -m research_gap.verification`. Record per stage, from the progress lines: calls, seconds, provider calls and coverage, new studies, full texts, checks, and corpus changes.
3. **Decide the numbers.**
   - If a round uses ≤ 8 calls and the 2 rounds take ≤ about 8 minutes, keep EV-C.
   - Otherwise, change only `VerificationLimits` defaults, update the spec's EV-C row, `ARCHITECTURE.md` and the tests that assert them, all in one change. Budget rule 3 of the developer guide applies.
4. **Stability (3 ideas × 2 runs).** Use the DF-T9 public ideas, so the fast-path results are known. Record per run:
   - final outcomes per gap;
   - tiers;
   - calls;
   - wall time;
   - new studies attempted and analysed;
   - coverage;
   - replay calls (must be 0).
5. **Audit (read-only).** For 2 runs, check by hand every `reject` and `retain`: does the cited quote say what the decision claims, and is it the exact study version cited? Record the result. Here an AI self-review is not an independent human review; say which one was done.

## Files

- Edit: [verification.md](../../verification.md) (the live section), [spec.md](../../spec.md) (EV-C fixed, with date), `ARCHITECTURE.md` (only if the numbers change), `DEVELOPER_GUIDE.md` (Engine 5 status and run command)
- `.local/` stays git-ignored. Copy only the summary numbers into the docs.

## Out of scope

The controlled experiment (Milestone 9), and the orchestration `--full` mode.

## Done when

- [x] The probe and the 6 stability runs are recorded.
- [x] EV-C is fixed and dated.
- [x] The audit is recorded.
- [x] Every Milestone 7 checklist item in `verification.md` is ticked or carries a written limitation.

**As built.**
- The stability runs used copies of the DF-T9 jobs of ideas 2, 4 and 5, which had the stable verdicts. Their fast-path results are therefore the recorded ones, and the originals were not touched.
- The probe found 3 defects, fixed spec-first before the stability runs (T03-12, T06-15, T07-21/22, T09-19).
- EV-C is kept: at most 6 calls a round and 12 a run, 356 s at most. The audit was an AI self-review of 5 decisions in 3 runs, with 1 not supported. That case is recorded as a limitation for an owner decision.

# Engine 5 — verification and handoff

**Status (2026-12-12):** Planned. EV-T00 (readiness review) is done. No Engine 5 code or tests exist yet. Baseline on `feature/engine-5` (code identical to `70d4692`): `Ran 450 tests in 216.287s — OK (skipped=4)`.

## How Engine 5 works

```text
Stored GapDiscoveryResult (<= 5 first revisions) + starting corpus/snapshot   (read-only, 0 calls)
  round r = 1..2 while gaps are active and budget remains (<= 8 calls / round, <= 16 total):
    critic_plan (assess on existing evidence; reject/refine/search; 1 counter + <=1 supporting query)
    -> critic search (providers, write-ahead journal, coverage) -> dedupe (EV-K) -> <= 10 new studies
    -> screen (<= 2 calls) -> admit (<= 45) + <= 2 full texts -> index -> new corpus_id -> Engine 3 rebuild
    -> <= 2 on-demand checks of new full texts (2 calls each) -> rebuild
    -> critic_reassess every active revision (refine -> new revision, rechecked next round)
  finalize: one Decision per gap's latest revision on final_corpus_id
```

## Per-task evaluation records

Each task records its own results in its `evaluation.md`. This file collects the milestone-level checks.

| Task | Evaluation | Status |
| --- | --- | --- |
| EV-T00 | [readiness](tasks/EV-T00-readiness/evaluation.md) | Done; EV-H and EV-L approved 2026-12-12 |
| EV-T01 | [contracts](tasks/EV-T01-contracts/evaluation.md) | Done 2026-12-12 (15 tests) |
| EV-T02 | [dataset](tasks/EV-T02-dataset/evaluation.md) | Done 2026-12-12 (frozen, 9 tests) |
| EV-T03 | [ledger](tasks/EV-T03-ledger/evaluation.md) | Done 2026-12-12 (12 tests) |
| EV-T04 | [registry and seam](tasks/EV-T04-registry-seam/evaluation.md) | Done 2026-12-12 (14 tests; live-copy digests identical) |
| EV-T05 | [search](tasks/EV-T05-search/evaluation.md) | Done 2026-12-12 (18 tests) |
| EV-T06 | [ingest](tasks/EV-T06-ingest/evaluation.md) | Done 2026-12-12 (13 tests) |
| EV-T07 | [critic](tasks/EV-T07-critic/evaluation.md) | Done 2026-12-12 (20 tests) |
| EV-T08 | [reconciler](tasks/EV-T08-reconciler/evaluation.md) | Done 2026-12-12 (18 tests) |
| EV-T09 | [workflow and CLI](tasks/EV-T09-workflow/evaluation.md) | Not started |
| EV-T10 | [acceptance and replay](tasks/EV-T10-acceptance/evaluation.md) | Not started |
| EV-T11 | [live](tasks/EV-T11-live/evaluation.md) | Not started |

## Milestone checks

| Check | What must happen | Covers | Evidence from | Result |
| --- | --- | --- | --- | --- |
| EV-V01 · Four decision verdicts | `engine5-critic-v1` S1 exercises `retain`, `refine`, `reject` and `uncertain`. In `edge-latency-v1`, `gap-v1` is `uncertain` on `starting-v1` and `reject` on `expanded-v2`, citing `known-counterexample` | EV-05 | EV-T08 (T08-1), EV-T10 (T10-V01) | — |
| EV-V02 · Refinement recheck | `rev-2` links to `rev-1` and is freshly assessed. A late refine ends `uncertain` | EV-06 | T08-2, T08-3, T10-V02 | — |
| EV-V03 · Cross-candidate reassessment | Evidence found for one gap changes another gap's verdict | EV-03, EV-04 | T08-4, T10-V03 | — |
| EV-V04 · Global limits and early stop | No round 2 searches for resolved gaps. Existing studies use 0 slots. 2 rounds, 10 per round and 45 in total hold strictly | EV-01, EV-02, EV-07 | T05-9…12, T08-5, T10-V04 | — |
| EV-V05 · Outage honesty and crash replay | A total outage gives no `retain`. Resuming after a crash at each point (P1–P11) duplicates nothing | EV-08, EV-09 | T05-6, T07-7, T10-P1…P11, T10-V05 | — |
| EV-C · Budget fixed | Live probe and stability runs measured; numbers fixed | EV-C | EV-T11 | — |

## Report decisions and coverage separately

Report these separately, and never drop `uncertain` outcomes:

- the counts of `retain`, `refine`, `reject` and `uncertain`;
- the tier of each final decision;
- `final_corpus_id`;
- the attempted and analysed studies;
- the provider coverage per round;
- the early-stop counts.

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit, commands and pass and fail counts are recorded here.
- [ ] Every emitted `CandidateRevision` and `Decision` passes `contracts.py`, and every evidence ID resolves in its corpus (T10-A1).
- [ ] The `--fixture`, `--discover` and fast-path replays are unchanged (T04-15, T10-A2).
- [ ] The demo path is traced end to end: cited passage → counter search → final critic decision on `final_corpus_id`.
- [ ] Remaining limitations are recorded before Milestone 7 is closed.

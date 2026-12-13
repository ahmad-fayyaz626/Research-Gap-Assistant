# Engine 5 — verification and handoff

**Status (2026-12-12):** EV-T00 to EV-T10 are done and tested offline. EV-V01 to EV-V05 pass on the frozen fixtures. EV-T11 (live probe and 6 stability runs, owner approved) is done: EV-C is fixed unchanged. The probe found 3 defects, each fixed spec-first before the stability runs. The planning baseline on `feature/engine-5` (code identical to `70d4692`) was `Ran 450 tests in 216.287s — OK (skipped=4)`. The offline suite after EV-T10 was `Ran 607 tests in 519.984s — OK (skipped=4)`. After the EV-T11 fixes (`4e187b3`) it is `Ran 613 tests in 339.110s — OK (skipped=4)`. EV-T12 (evidence adjudication, rule EV-O, owner approved) is implemented and live-validated in two sets, and awaits owner review. The owner kept the budget unchanged (B-T12 option 1). Defect D-T12-1 (carried-forward codes) is fixed with owner approval; P-2 and the study-label correction are proposals only; nothing is pushed or merged. The suite after EV-T12 is `Ran 643 tests in 636.456s — OK (skipped=4)`, after validation set 2 (`bf5be4a`) `Ran 643 tests in 575.040s — OK (skipped=4)`, and after the D-T12-1 fix `Ran 647 tests in 505.949s — OK (skipped=4)` (643 passed, 4 skipped). EV-T13 (gap validity, adjudication consistency, rule-set pinning with historical replay, study labels; owner approved) is implemented and verified offline: `Ran 676 tests in 389.362s — OK (skipped=4)` (672 passed, 4 skipped, 0 failed, 0 errors). Its two-pass live validation awaits separate owner approval.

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
| EV-T09 | [workflow and CLI](tasks/EV-T09-workflow/evaluation.md) | Done 2026-12-12 (19 tests) |
| EV-T10 | [acceptance and replay](tasks/EV-T10-acceptance/evaluation.md) | Done 2026-12-12 (19 tests) |
| EV-T11 | [live](tasks/EV-T11-live/evaluation.md) | Done 2026-12-12 (1 probe + 6 stability runs; 3 fixes with 6 new tests) |
| EV-T12 | [adjudication](tasks/EV-T12-adjudication/evaluation.md) | Implemented 2026-12-12 (30 tests; set 1: 6 live runs, probe check, manual audit of 18 decisions, controlled v2 re-adjudication ×2; set 2: 6 live runs with v2 and a manual audit of all 15 adjudications). Awaiting owner review |
| EV-T13 | [gap validity](tasks/EV-T13-gap-validity/evaluation.md) | Implemented and verified offline 2026-12-12 (29 tests; 19 saved runs replayed with 0 calls; dataset `engine5-adjudication-v2` frozen; D-T13-1 fixed). Live validation awaits owner approval |

## Milestone checks

| Check | What must happen | Covers | Evidence from | Result |
| --- | --- | --- | --- | --- |
| EV-V01 · Four decision verdicts | `engine5-critic-v1` S1 exercises `retain`, `refine`, `reject` and `uncertain`. In `edge-latency-v1`, `gap-v1` is `uncertain` on `starting-v1` and `reject` on `expanded-v2`, citing `known-counterexample` | EV-05 | EV-T08 (T08-1), EV-T10 (T10-V01) | **Pass** offline 2026-12-12. S1 through `run_verification` and the CLI gives G1 reject (verified), G2 retain (abstract, 2 studies), G3 → G3′ retain, G4 uncertain and G5 reject. The edge-latency trace holds |
| EV-V02 · Refinement recheck | `rev-2` links to `rev-1` and is freshly assessed. A late refine ends `uncertain` | EV-06 | T08-2, T08-3, T10-V02 | **Pass** offline 2026-12-12. G3′ has its own plan and reassessment. In S6, G3″ is `uncertain` / `refined_without_recheck` and inherits nothing |
| EV-V03 · Cross-candidate reassessment | Evidence found for one gap changes another gap's verdict | EV-03, EV-04 | T08-4, T10-V03 | **Pass** offline 2026-12-12. G5's own counter query found nothing new (`no_new_hits`). N1, found by G1's counter query, rejects G5 |
| EV-V04 · Global limits and early stop | No round 2 searches for resolved gaps. Existing studies use 0 slots. 2 rounds, 10 per round and 45 in total hold strictly | EV-01, EV-02, EV-07 | T05-9…12, T08-5, T10-V04 | **Pass** offline 2026-12-12. Round 2 queries only for G3′ and G4. S3: 3 existing copies, 1 ambiguous new study (X) and 5 attempted. S4: 25 + 10 + 10 = 45, 0 slots left, 2 rounds |
| EV-V05 · Outage honesty and crash replay | A total outage gives no `retain`. Resuming after a crash at each point (P1–P11) duplicates nothing | EV-08, EV-09 | T05-6, T07-7, T10-P1…P11, T10-V05 | **Pass** offline 2026-12-12. S5: all `uncertain`, G2 `retain_without_counter_search`, every source `failed`, status `partial`, 4 calls. P1–P11: no duplicate rows, ≤ uninterrupted + 1 calls, ≤ 16. A crash on the last allowed call ends that stage honestly incomplete (P6 at the default cap, P8). See EV-T10 |
| EV-C · Budget fixed | Live probe and stability runs measured; numbers fixed | EV-C | EV-T11 | **Fixed unchanged** 2026-12-12. At most 6 calls a round and 12 a run. 115–356 s. Zero-call identical replay in 7 of 7 runs |
| EV-O · Evidence adjudication | Every reject and retain is adjudicated against its quotes. Anything not upheld fails closed to `uncertain`, never flipped. Retention is verified or provisional | EV-O | EV-T12 | **Pass** offline (T12-1…T12-20) and live 2026-12-12. All 4 unsupported live rejects, including the EV-T11 probe reject, were stopped. v2 agrees with the manual audit on 17 of 18, with identical verdicts on 2 passes. With adjudication: 9–15 calls a run, at most 8 a round, 190–387 s, 6 of 6 identical zero-call replays. Set 2 (v2, budget unchanged per the owner's B-T12 decision): 10 retain (8 verified, 2 provisional), 0 reject, 2 uncertain; audit agreement 12 of 15 (3 upholds of restated findings, P-2); 0 supported decisions failed closed; 7–14 calls a run, at most 7 a round, 150–440 s; 2 checks skipped for budget; 6 of 6 identical zero-call replays. D-T12-1 (carried-forward retains lost their adjudication codes) fixed and checked offline on all 12 saved EV-T12 runs with no call. **EV-T13 (offline only):** gap form in the same call (a reported finding or unclear form cannot be retained; a missing evaluation needs a stated absence; a conflict needs 2 distinct studies), the consistency rule (`adjudication_inconsistent`), the rule-set pin (`ev-t12` / `ev-t13`) and the study-label rule. All pass offline; on the frozen dataset, the v3 rules applied to the recorded model assessments with the AI-assigned gap forms reproduce the expected decision on all 33 items. That is a rule check, not a measure of model accuracy, since the model has not yet produced gap forms. Not yet validated live |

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

- [x] Tested commit, commands and pass and fail counts are recorded here (offline: `4e187b3`, 613 OK, 4 skipped; live: see below).
- [x] Every emitted `CandidateRevision` and `Decision` passes `contracts.py`, and every evidence ID resolves in its corpus (T10-A1, offline: S1, S3, S4, S5 and S6).
- [x] The `--fixture`, `--discover` and fast-path replays are unchanged (T04-15, T10-A2, T09-16; offline).
- [x] The demo path is traced end to end: cited passage → counter search → final critic decision on `final_corpus_id`. In live run 2a: PaperQA's verified limitation (`arxiv:2312.07559v2`, p. 9), then the counter query "scientific question answering source reliability assessment answer accuracy calibration" (10 new studies), then `retain` (verified) on the round-1 corpus. It replays with 0 calls.
- [x] Remaining limitations are recorded before Milestone 7 is closed (below).

## Live runs (EV-T11, 2026-12-12, owner approved)

These are live-provider demonstrations, not experimental results. Full table: [EV-T11 evaluation](tasks/EV-T11-live/evaluation.md).

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
# probe: submit, then worker --discover --once, then research_gap.gaps, then:
.\.venv\Scripts\python -m research_gap.verification --database "$D/jobs.sqlite3" --session-id <s> --job-id <j> `
  --storage "$D/sources" --vector-path "$D/vectors" > "$D/logs/verify.json" 2> "$D/logs/verify.log"
# run the same command again: replay (0 calls, identical JSON)
```

- **Runs.**
  - 1 probe: a new job on idea 4, Engine 5 at `ec7c6d2`.
  - 6 stability runs: copies of the DF-T9 jobs of ideas 2, 4 and 5, runs a and b, at `4e187b3`.
- **Budget.**
  - At most 6 calls a round and 12 a run, against 8 and 16.
  - Wall time 115–356 s, median 270 s.
  - 45 attempted studies in 4 runs, 44 in 1. Never more than 10 new studies a round.
  - The replay was identical with 0 calls in 7 of 7 runs.
- **Outcomes.**
  - 14 final decisions: 11 `retain` (8 verified), 1 `reject` and 2 `uncertain`.
  - Ideas 2 and 4 gave the same outcomes in runs a and b. Idea 5's fast path gave 1 gap in a and 3 in b.
- **Coverage.**
  - The probe's arXiv search was `partial`, then `failed` (timeout, 429), so its status is `partial`.
  - Every stability run had complete coverage.
- **Defects found and fixed (spec, then test, then code):**
  - The loader refused every live job: T03-12, `ec7c6d2`.
  - Partially parsed full texts went unreported: T06-15.
  - A 20-study brief could not fit the context: T07-21, T07-22 and T09-19, `4e187b3`. The fix's study omission was used live in 4 round-2 reassessments, and each was answered.
- **Audit (AI self-review, not an independent human review).**
  - 5 decisions in 3 runs. All 5 citations resolve to the exact version, location and offsets.
  - 4 of the 5 are supported by their quotes. The probe's `reject` is not: the quotes describe the basis study but do not settle the gap, and the critic's own reason says so.

## Remaining limitations (Milestone 7)

- **Semantic support is not checked by rule.** EV-05 validates identity, tier, corpus and search rules, not that quotes settle a `reject`/`retain` (probe audit). *Addressed by EV-T12 (EV-O): adjudication, plus the self-source rule. Its own limitations L-T12-1…9 and the proposals P-1 to P-3 are in the [EV-T12 task](tasks/EV-T12-adjudication/task.md). P-2 and the label correction are implemented in [EV-T13](tasks/EV-T13-gap-validity/task.md), offline only so far; P-1 and P-3 stay open.*
- **The round checks verified nothing live.** 23 checks gave 0 verified, all `unresolved` or `evidence_found_unverified`, and they use 2 calls a round. The verified tiers come from the fast path's limitation reads.
- **Most retains restate a reported limitation.** A retain means the counter search (10–20 new studies) found nothing against it. That is search-bounded, not proof of absence.
- **Study omission.** A large round-2 brief leaves out the earlier round's studies (`brief_truncated`). Those studies were judged in round 1, but a round-2 decision does not see them.
- **Small sample.** 3 ideas × 2 runs plus 1 probe, on the included Luna route only. Live results vary with provider results; never report them as an experiment.
- **arXiv rate limits** made the probe's coverage partial. It is reported, never hidden.


## Interactive counter searches, 2026-12-13

Controlled tests covered invalid planning, bounded recovery, counterexamples, unavailable evidence and replay. A live dashboard run searched three revisions in round one and two in round two. No studies were omitted from the critic for context size. Of 20 additional studies attempted, 15 were analyzed. One incompatible judgment on the same evidence remained uncertain. All four distinct citations used in final decisions resolved through the scoped passage API. The historical audit replayed and refinalized three reports on copies with zero new dispatches, call rows or ledger rows. All matched stored results and the originals were unchanged. See the [five-engine audit](../platform/decision-first/verification.md).

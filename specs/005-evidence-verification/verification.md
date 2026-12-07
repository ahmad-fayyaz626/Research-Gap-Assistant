# Engine 5 — verification and handoff

**Status:** Planned. Implementation and tests have not run.

## How Engine 5 works

```text
CandidateRevisions (<= 5) + Starting CorpusSnapshot
  -> Assess existing corpus & ComparisonSnapshot
  -> Up to 2 Critic Rounds (supporting + counterexample queries; <= 10 new unique studies/round, <= 45 total)
  -> Milestone 4 (Acquire & Index) -> Engine 2 (Extract) -> Advance CorpusSnapshot -> Engine 3 (Rebuild Graph)
  -> Reassess all gaps (handle refine -> new CandidateRevision recheck; early-stop decisive gaps)
  -> Commit final Decisions pinned to final_corpus_id in SQLite
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| EV-V01 · Four decision verdicts | Seeded pool exercises `retain`, `refine`, `reject`, and `uncertain`; `edge-latency-v1` resolves `gap-v1` as `uncertain` on `starting-v1` and `reject` on `expanded-v2` citing `known-counterexample`. | EV-05 |
| EV-V02 · Refinement recheck | Refining `rev-1` produces `rev-2` (`previous_revision_id="rev-1"`); `rev-2` is freshly assessed and receives `uncertain` if budget expires first. | EV-06 |
| EV-V03 · Cross-candidate reassessment | Evidence acquired while verifying candidate A updates `CorpusSnapshot` + Engine 3 graph and changes candidate B's verdict. | EV-03, EV-04 |
| EV-V04 · Global limits & early stop | Decisive rejection in Round 1 issues zero Round 2 searches for that gap; already-attempted studies take `0` new slots; caps of `2` rounds, `10`/round, and `45` total hold strictly. | EV-01, EV-02, EV-07 |
| EV-V05 · Outage honesty & crash replay | Total critic outage leaves unverified gaps `uncertain` (never `retain`); interrupting mid-round and resuming preserves corpus state, study counts, revisions, and decisions without duplicates. | EV-08, EV-09 |

## Report decisions and coverage separately

Report counts of `retain`, `refine`, `reject`, and `uncertain` decisions, `final_corpus_id`, total unique `attempted_studies` vs `analyzed_studies`, per-round provider coverage, and early-stop counts without dropping `uncertain` outcomes.

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit/revision, commands, and pass/fail counts recorded here.
- [ ] Every emitted `CandidateRevision` and `Decision` passes `contracts.py` and `FrozenExample` scoping rules.
- [ ] Course demo path traced end-to-end (cited passage → counter-search → final critic decision on `final_corpus_id`).
- [ ] Remaining limitations recorded before closing Milestone 7.

# EV-T07 · Evaluation

**Test file:** `tests/verification/test_critic.py`. The tests use a scripted model (the `Model` class pattern from `tests/test_gap_discovery.py`), snapshots built from `engine5-critic-v1` and `edge-latency-comparison-v1` (`direct_input` + `ComparisonEngine().assemble`), and a temporary job database.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T07-1 | Plan call on 5 revisions; the reply asks `search` for all of them | 1 call reserved under `verification`. Queries are validated. 1 counter query per revision |
| T07-2 | Plan reply with `retain` | Rejected (`retain_before_search`). The revision stays active and unsearched |
| T07-3 | Plan reply with `reject`, citing a verified alias of an existing study | A `CriticDecision(reject, verified, stops_search=True)` on the current corpus |
| T07-4 | Reassess with an unknown alias | That item is rejected (`unknown_alias`) and the revision is `uncertain`. A valid sibling item is kept |
| T07-5 | Reassess with one alias on both sides | Rejected (`both_sides`) |
| T07-6 | Reassess `reject` that cites only an abstract alias | Accepted, tier `abstract`, even if the reason text claims it is verified |
| T07-7 | Reassess `retain` for a revision that was not counter-searched (outage) | Downgraded to `uncertain` (`retain_without_counter_search`) |
| T07-8 | Reassess `retain` with support from 1 study at abstract tier | `retain`, `abstract`, `stops_search=False` |
| T07-9 | Reassess `retain` with support from 2 distinct studies, or verified | `stops_search=True` |
| T07-10 | `refine` whose wording says no research exists anywhere | `uncertain` (`invalid_refinement`) |
| T07-11 | `refine` with an unchanged claim, or with no supporting alias | `uncertain` (`invalid_refinement`) |
| T07-12 | Every mapped evidence ID resolves in `load_comparison_input(corpus)` | Yes. A forged ID causes a raised error, not a silent pass |
| T07-13 | The decision corpus is a superset of the revision corpus | Enforced. A revision on a corpus that is not a subset raises |
| T07-14 | Invalid JSON twice, then valid | Retried within `attempts`. The calls are counted. The result comes from the valid reply |
| T07-15 | Invalid JSON until the cap is reached | Every revision `uncertain` (`critic_unavailable`). No dispatch beyond the remaining budget |
| T07-16 | Replay of a settled plan or reassess | 0 calls, the same decisions |
| T07-17 | Brief too large at 400 characters | Shortened to 250, then 150. Every alias is kept. If even 150 does not fit: `context_limit`, and all revisions `uncertain` |
| T07-18 | **`edge-latency-v1`:** reassess `gap-v1` on `starting-v1`, scripted to cite `reported-limitation` as support, after a counter search with pages | `uncertain` or `retain` as scripted. With the scripted `retain` and a single abstract-or-verified study, `stops_search=False` |
| T07-19 | **`edge-latency-v1`:** reassess `gap-v1` on `expanded-v2`, scripted `reject` citing the follow-up study's latency evidence | `reject`. The conflicting evidence resolves to study `counterexample` with the quote of passage `known-counterexample`. Tier `verified` |
| T07-20 | What the model receives | Only the idea, revisions, titles, aliases, values and quotes. No raw evidence IDs, file paths or keys (payload inspection) |
| T07-21 | Brief too large even at 150 characters, with a study priority order given (found live in EV-T11: 23 studies, 102 items, 45 KB against 28.8 KB) | Whole studies are left out, lowest priority first, at the 150 cut, until the request fits. Studies whose evidence a revision cites are never left out. The payload gains `omitted_studies` (count and a note that absence from the request is not absence of evidence). Every judgement of the call carries `brief_truncated`, `CriticRound.omitted` lists the left-out studies, and an alias of a left-out study is `unknown_alias` |
| T07-22 | A brief that fits, with a priority order given | The payload is byte-identical to the call without one: no `omitted_studies` key and no `brief_truncated` code. Without a priority order, T07-17 is unchanged: a brief too large at 150 is refused as `context_limit` |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_critic.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T07-1 to T07-22 pass, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T07 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_critic.py" -v` | 20 / 20 OK | T07-1 to T07-20. T07-18 and T07-19 use `edge-latency-comparison-v1` (starting-v1, expanded-v2) |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 551 tests — OK (skipped=4)` | 531 + 20 new. After this run, two small validator edits were made: plan-refine queries are kept, and a model-given `uncertain` has no reason code. `test_critic.py` was rerun (20 OK), and the full suite runs again at EV-T08 |
| 2026-12-12 | EV-T11 fixes on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_critic.py" -v` | 22 / 22 OK; full suite `Ran 613 tests — OK (skipped=4)` | T07-21 and T07-22 added after the live probe. T07-17 unchanged and passing. Offline on a copy of the probe job, the round-2 brief (23 studies) fits at 27,675 bytes (plan, 12 kept) and 28,726 bytes (reassessment, 13 kept: the 10 round-2 studies and 3 examined), budget 28,768 |

# EV-T05 · Evaluation

**Test file:** `tests/verification/test_search.py`. The tests use frozen providers built from the `engine5-critic-v1` pool, a fake clock, a recorded `wait` and a fake ranker.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T05-1 | 3 queries × 3 providers, all succeed | 9 provider calls. One `discovery_attempts` row per call, under a `critic:` key. Coverage `complete` for each source |
| T05-2 | The provider is called only after its row exists | The fake provider asserts the row exists before it answers (write-ahead) |
| T05-3 | Crash after reserving, before settling; then re-run | The interrupted row counts as a call. One bounded retry. No call beyond `max_provider_calls_per_round` |
| T05-4 | Spacing: arXiv min 3 s, CORE 6 s | The recorded waits respect the spacing, counted from the last `started` per source |
| T05-5 | arXiv 429 without `Retry-After` | A 10 s wait, then one retry. If the time budget is too short, `unattempted` (`provider_delay_exceeds_budget`) |
| T05-6 | Outage: all providers raise | Coverage `failed` for each source. No revision is counter-searched. `selected == ()` |
| T05-7 | CORE without a key | CORE `unattempted` / `credential_error`, and the other providers still run |
| T05-8 | Records outside the date range or in another language | Excluded, with reasons. Never selected |
| T05-9 | S3 dedupe: CORE copy, OpenAlex DOI copy and arXiv preprint copy of shortlisted studies | 3 existing hits. 0 slots. Their provenance is kept |
| T05-10 | S3 ambiguous: the same title with other authors | A new study, listed in `ambiguous`, not merged |
| T05-11 | S4 caps: 30 new hits, 25 attempted | 10 selected in round 1. When 44 are attempted, 1 is selected (`global_cap`) |
| T05-12 | Fairness: 3 revisions, 12 new hits each | Round-robin: 4, 3, 3 (plan order), counter hits first within each revision |
| T05-13 | Replay of a round whose selection is stored | No provider call, no ranker call, the same selection |
| T05-14 | New `RankedStudy` IDs and ranks | IDs come from `study_groups`. Ranks continue after the shortlist. No ID collides with `job_studies` |
| T05-15 | Query text and filters sent to providers | Only the terms plus the stored date and language filters. No idea text, no claim text |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_search.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T05-1 to T05-15 pass, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T05 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_search.py" -v` | 18 / 18 OK | T05-1 to T05-15 (T05-5 and T05-11 have two tests each), plus per-revision coverage: a revision counts as counter-searched only when its counter query got a page |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 518 tests — OK (skipped=4)` | 500 + 18 new |

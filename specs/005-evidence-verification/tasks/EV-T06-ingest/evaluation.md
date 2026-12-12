# EV-T06 · Evaluation

**Test file:** `tests/verification/test_ingest.py`. The tests use a seeded `engine5-critic-v1` job, a scripted screening model, a fake PDF fetcher (one-page PDFs from the dataset's `pool_documents`) and the in-memory test index used by the existing RAG tests.

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T06-1 | 10 new studies with abstracts | 2 screening calls (5 + 5), concurrent. Results are stored under `verification_screening`, `result:round1` |
| T06-2 | Replay of the screening | 0 calls, and the same result |
| T06-3 | Only 1 call left in the budget | One batch is screened. The other 5 studies are `unscreened` with `screening_budget`. Nothing is dispatched beyond the cap |
| T06-4 | A study without an abstract | `no_abstract`, and no call is spent on it |
| T06-5 | Full text: 5 studies have PDF locations | At most 4 tries and at most 2 full texts. The others are abstract-only with `full_text_not_requested` |
| T06-6 | Admission at 44 attempted | 1 admitted, `cap_reached`, and the total never goes above 45 |
| T06-7 | After commit | A new `corpus_id` whose document set is a strict superset of the previous one. The previous snapshot is unchanged |
| T06-8 | Engine 3 rebuild | The new snapshot has rows for the new studies, with titles, their `abstract_stated` cells and their full-text verified claims, where present |
| T06-9 | Corpus `c0` after ingestion | Its `input_digest` and its stored snapshot are unchanged (EV-L invariant) |
| T06-10 | Crash after admission, before indexing; then re-run | No new admission rows, no duplicate documents, no second download, indexing completes, and the corpus holds exactly the documents committed before the crash. (Comparing the corpus ID with a separate crash-free job is not possible: a test PDF's bytes, and so its document ID, contain a creation time.) |
| T06-11 | Crash during screening (one batch settled, one pending); re-run | The settled batch replays. The pending one is counted (unresolved) and retried within the cap |
| T06-12 | Outage round (empty selection) | No calls, no admission, and the corpus is unchanged |
| T06-13 | Attempted vs analysed | A study whose PDF failed and that has no abstract observation counts as attempted but not analysed |
| T06-14 | A PDF from an arXiv location listed on a non-arXiv version | Not attached to that version (exact-version rule). The rule is enforced where the record is built: OpenAlex lists a PDF only for an open `publishedVersion`, so a submitted arXiv PDF never becomes an OpenAlex PDF location. Acquisition attaches a PDF to the version that lists it, and an arXiv record's own PDF route is built from its own ID |
| T06-15 | Which acquired documents the round reports as full text (found live in EV-T11) | A full text parsed `parsed` or `partial` counts, the same rule as `full_text_version`, which the checks read. `failed`/`unavailable` parsing and abstract-only documents do not |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_ingest.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T06-1 to T06-15 pass, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| 2026-12-12 | EV-T06 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_ingest.py" -v` | 13 / 13 OK | T06-1 to T06-14 (T06-7, T06-8 and T06-9 share one test), plus a model-route check for `screen_studies` |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 531 tests — OK (skipped=4)` | 518 + 13 new |
| 2026-12-12 | EV-T11 fixes on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_ingest.py" -v` | 14 / 14 OK; full suite `Ran 613 tests — OK (skipped=4)` | T06-15 added after the live probe |

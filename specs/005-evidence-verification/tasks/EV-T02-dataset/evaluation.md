# EV-T02 · Evaluation

**Test file:** `tests/verification/test_dataset.py`

## Test cases

| ID | Case | Expected |
| --- | --- | --- |
| T02-1 | Load the JSON and validate the `GapDiscoveryResult` and the revisions with the real contracts | Valid. 5 candidates on `c0`. Every revision is a first revision |
| T02-2 | Every quote in `starting` and `pool_documents` | Exact substring at the stated offsets |
| T02-3 | The `starting` spec through `direct_input` and `ComparisonEngine().assemble` | Builds a snapshot. Every candidate `evidence_id` resolves in it |
| T02-4 | No real identifiers | Every DOI starts with `10.5555/`. Every arXiv ID starts with `2999.` |
| T02-5 | Each scenario's expected block names only known gaps, studies and quotes | Yes |
| T02-6 | S3 copies share an RD-05 key with their shortlisted study. The ambiguous record shares only the title | Yes (checked with `study_groups`, `doi_key`, `arxiv_key`, `author_key`) |
| T02-7 | S4 offers at least 20 new, unique, eligible studies | At least 20 |
| T02-8 | The `meta` block includes the change policy and states that the review is an AI self-review | Present |
| T02-9 | The file is frozen: its SHA-256 (LF-normalized) is recorded in `meta` and in `README.md` | Recorded, and the test checks it |

## Dataset review (fill in before freezing)

For each scenario, check by hand that the expected outcome follows from EV-G and EV-H and from the quotes. Record any disagreement and how it was resolved.

| Scenario | Checked by | Agrees with the rules? | Note |
| --- | --- | --- | --- |
| S1 | | | |
| S2 | | | |
| S3 | | | |
| S4 | | | |
| S5 | | | |
| S6 | | | |
| S7 | | | |

## Commands

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -p "test_dataset.py" -v
.\.venv\Scripts\python -m unittest discover -s tests -v
```

## Pass rule

T02-1 to T02-9 pass, the review table is filled in, and the full suite passes.

## Results

| Date | Commit | Command | Result | Note |
| --- | --- | --- | --- | --- |
| | | | | |

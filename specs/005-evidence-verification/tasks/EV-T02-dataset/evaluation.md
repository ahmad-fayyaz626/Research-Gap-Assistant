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
| T02-9 | The file is frozen: its SHA-256 (LF-normalized) is recorded in `README.md` and in the test (a file cannot hold its own hash, so it is not in `meta`) | Recorded, and the test checks it |

## Dataset review (fill in before freezing)

For each scenario, check by hand that the expected outcome follows from EV-G and EV-H and from the quotes. Record any disagreement and how it was resolved.

| Scenario | Checked by | Agrees with the rules? | Note |
| --- | --- | --- | --- |
| S1 | Claude (AI self-review) | Yes | G1: conflicting = N1's verified check claim, so `verified`; stops (EV-H 3, 4). G2: support from B (verified) and C (abstract), so `abstract`; 2 distinct studies, so it stops; its counter query returns a page. G3: refine with D + N3, so `abstract`; G3′ is rechecked in round 2 and retained (2 studies). G4: `uncertain` both rounds. G5: reject on N1's abstract statement, so `abstract`; its own query finds nothing new (cross-candidate, EV-04). Calls 5 + 3 = 8. Round 1 decisions of G1, G2 and G5 are re-stamped on the final corpus (`carried_forward`) |
| S2 | Claude (AI self-review) | Yes | Follows from S1: round 2 is active only for G3′ and G4 |
| S3 | Claude (AI self-review) | Yes | CORE copy of A: same normalized title and the same author surnames. OpenAlex copy of B: the same DOI after `doi_key`. arXiv copy of D: the same arXiv key. X: F's title with other authors, so a new study flagged ambiguous, never merged (EV-K). New in round 1: N1, N2, N6, N3, X |
| S4 | Claude (AI self-review) | Yes | 6 starting + 19 padding = 25 attempted. Round 1: 4 pool + 6 bulk = 10. Round 2: N4, N5 + 8 bulk = 10. Total 45, 0 left |
| S5 | Claude (AI self-review) | Yes | No provider page in either round, so the proposed retain of G2 is downgraded to `uncertain` / `retain_without_counter_search` (EV-H 2, EV-08). No new study; calls 2 + 2 = 4 |
| S6 | Claude (AI self-review) | Yes | G3′ is refined in round 2, so G3″ has no recheck budget left: `uncertain` / `refined_without_recheck`. It does not inherit (EV-06) |
| S7 | Claude (AI self-review) | Yes | G1 cites E999: `unknown_alias`. G2 has B on both sides: `both_sides`. G5 claims "verified" in its reason but cites an abstract alias: the tier is recomputed as `abstract` (EV-H 3). One round |

Two changes were made during the review, before freezing. (1) The expected `reason_codes` lists the codes that must be present, and other codes may be added. This avoids tying the dataset to incidental codes. (2) S1's round 1 decisions carry `carried_forward` on the final corpus (EV-T08 rule 6). The refined and candidate texts were also checked against `UNIVERSAL_WORDING`: 24 texts, 0 matches.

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
| 2026-12-12 | EV-T02 commit on `feature/engine-5` | `unittest discover -s tests/verification -t tests -p "test_dataset.py" -v` | 9 / 9 OK | T02-1 to T02-9. Frozen SHA-256 (LF) `8ceb721d787b9a77624836c8e9e5efd22a80e013410b90898ea0ca629d2bcd0b` |
| 2026-12-12 | same | `unittest discover -s tests -v` | `Ran 474 tests — OK (skipped=4)` | 465 + 9 new; no existing test changed |

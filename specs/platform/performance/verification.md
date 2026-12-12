# M1 verification

## Live demonstration baseline, 2026-12-12

The saved Luna run took **488.87 seconds** through Engine 4. Discovery had partial coverage. It selected 25 studies, screened 12 and acquired 3 full texts. The idea verdict was tentative and zero literature gaps qualified for Engine 5. This measures time to a decision with no accepted candidate. Time to a verified gap remains unknown.

| Stage | Seconds | Share |
| --- | ---: | ---: |
| Indexing including any wait for warm-up | 123.01 | 25.2% |
| Discovery process | 103.31 | 21.1% |
| Screening | 84.43 | 17.3% |
| Literature gaps | 67.15 | 13.7% |
| Acquisition | 47.21 | 9.7% |
| Evidence checks within Engine 4 | 40.97 | 8.4% |
| Unattributed process and transition time | 11.04 | 2.3% |
| Initial decision | 10.43 | 2.1% |
| Comparison | 1.32 | 0.3% |

The three largest stages account for 63.6% of elapsed time. Even eliminating indexing entirely would leave 365.86 seconds. Reaching five minutes requires savings across stages.

- Full-text documents contributed 915 of 939 stored passages. Measure encoding and vector writes separately before changing the indexing strategy. The pipeline already starts background warm-up during screening and batches up to 64 passages per document.
- The discovery journal records 91.47 seconds inside the 103.31-second process. The last successful provider page arrived 34.08 seconds into the journal. The remaining time includes ranking and other work. Separate model initialization, encoding and provider waits in the next controlled comparison.
- Parser checkpoints account for 30.01 seconds within acquisition. Adding parser time to the table would double count it.
- Exclude the earlier 396.51-second demonstration from speed comparisons. Its gateway was unavailable during screening.

## Offline probe

The cached BGE model processed 939 passages in 38 batches. Model initialization and the first warm-up took 103.02 seconds. Encoding took another 135.48 seconds. This probe ran concurrently with the offline regression suite, so CPU contention and cache state limit comparisons. Its times belong to a separate process and cannot be added to or subtracted from the live baseline. Repeat on an idle host before using the probe as an optimization target.

## Reproduction

Both saved runs produced reports. All four profiler tests passed. The full offline suite ran 680 tests in 1072.366 seconds, with 676 passing and four optional model tests skipped. The test log included SQLite connection resource warnings and a Chroma dependency deprecation warning. No new live requests were made.

Use a local directory with the original timer's `timing.json` (seconds for `discovery`, `gaps`, optional `verify`, and `total`), `jobs.sqlite3`, `gaps.json` and, when timed, `verify.json`. The ordinary engine commands alone do not create the timer file. Use one fresh job per folder. Replaying saved results may reuse historic stage durations. The profile reads final database counts, including any later verification work.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '4'
$env:MKL_NUM_THREADS = '4'
python -m research_gap.performance .local/sample-gap-20261212-204426
python -m research_gap.performance .local/sample-gap-20261212-205115
python -m research_gap.performance .local/sample-gap-20261212-205115 --probe-encoding
python -m unittest discover -s tests -p test_performance.py -v
python -m unittest discover -s tests -q
```

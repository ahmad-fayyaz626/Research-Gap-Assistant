# M4 verification

## Saved job replay

Replayed a private copy of m3-live-yksm0azc through both CLI entry points with HTTPX sends blocked and Python stdout forced to cp1252. Both outputs decoded as ASCII JSON. The original ligature survived decoding. No model weight loading appeared. Both candidate records, the idea verdict, pinned snapshot, final snapshot and both retained decisions matched the stored run.

| Measured phase | Before | M4 |
| --- | ---: | ---: |
| Gaps replay process | 25.19 s | 12.73 s |
| Index stage on replay | 17.23 s | 0.16 s |
| Verification replay process | — | 7.79 s |

These are individual offline measurements with different host load. The earlier live verification took 315.60 seconds and included fresh searches. It cannot be compared with the replay time.

## Acceptance

The verification CLI ran the S1 four-outcome critic fixture with overlap on a fresh job, using the fixture's critic-only settings. Two rounds produced retain, refine, reject and uncertain. A sequential replay returned identical JSON and made zero new model calls.

The focused 32-test run passed, including timeout fallback, transient retry, incomplete indexes, provider authentication and critic ingestion. No fresh live execution or authenticated OpenAlex request was made. The eight-minute target remains unverified.

Final targeted regression run passed all 161 tests in 301.712 seconds. The log is local at .local/m4-final.log. Reproduce from PowerShell at the project root.

```powershell
$env:PYTHONPATH = "src;tests"
$env:HF_HUB_OFFLINE = "1"
$env:OMP_NUM_THREADS = "4"
$env:MKL_NUM_THREADS = "4"
python -m unittest -v test_decision_first_engine2 test_decision_first_engine4 test_acquisition test_rag test_performance discovery.test_providers discovery.test_workflow verification.test_ingest verification.test_replay verification.test_search verification.test_workflow verification.test_acceptance
```

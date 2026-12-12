# M5 verification

## Historical latency and consistency

The three M4 screening requests started within 36 ms. One succeeded in 72.64 s. Two returned inference_unavailable at 90.03 s, consistent with the configured 90 s deadline. Their retries succeeded in 34.26 and 31.87 s. These attempts overlap. Their durations must not be summed to estimate stage time. The journal cannot distinguish upstream queueing from generation latency. For new runs, the OmniRoute adapter prints a JSON event per request to stderr with schema, elapsed seconds, request timeout and transport outcome. It excludes prompts, keys and model responses. A received response still needs schema and evidence checks.

The new live CLI spreads 12 eligible abstracts across three calls of four when context permits. It preserves the original split for unfinished old runs. No hosted latency reduction has been measured.

The M3 and M4 saved runs had 16 common shortlist IDs, 34 distinct IDs and no exact common candidate sentences. Both had the same idea verdict. The M3 database has 1,681 stored passage rows and M4 has 1,910. Of those M4 rows, 111 repeat an exact passage text. This count is an upper bound on reuse across separate processes.

## Deterministic checks

- The pinned BGE encoder on 16 saved passages followed by their reverse reused 16 of 32 inputs. The minimum cosine similarity to unoptimized encoding was 0.9999999. A second invocation returned identical cached vectors in the correct order. The cache is private to each CLI encoder, bounded to 2,048 vectors, separated by token limit, and does not merge passage records.
- The two-round S1 fixture exercised retain, refine, reject and uncertain through the verification CLI. Sequential replay returned identical JSON and zero new model calls.
- An offline copy of the older M3 job replayed in 14.08 s for gaps and 13.26 s for verification. The gap records, snapshots and final decisions matched. These timings measure replay only. Saved historical wording remains unmodified.
- An initial CLI test expected a final unverified revision. The updated test checks that the final verdict is uncertain, records why and creates no unchecked revision. The separate 25-test critic and final-round rerun passed.
- Visible cutoff checks catch common endings and unbalanced parentheses. They cannot establish that every grammatically valid sentence is complete or that a claim is scientifically novel.

The broader run passed 143 targeted tests in 400.895 seconds. The 25-test run covers the later incomplete-reason change and overlaps the broader run. Do not sum these test counts. The full repository suite and a fresh hosted M5 run remain unmeasured.

# Plan

Reuse the ordered index consumer under the acquisition lock. Measure only the remaining drain time. Keep sequential scheduling available. Check every shortlisted document and the current index configuration before skipping warm-up. Use escaped JSON on both CLIs. For live PDF requests, continue to alternate locations after a deadline. Keep ordinary transient retries. Trim OpenAlex keys and report anonymous denials without exposing request data.

## Team guide

Use the existing gaps and verification commands. Both overlap acquisition and indexing by default. Pass `--sequential-index` to either command to wait for all downloads first. This switch affects scheduling only. Programmatic callers retain sequential execution unless they set `overlap_index=True`.

- The worker processes committed documents in order. The next comparison waits until every index attempt has settled. In overlap mode, index seconds measure the remaining wait. Compare acquisition plus index time across runs.
- A live transfer deadline ends attempts for that location. A different eligible URL can still succeed. Temporary server errors keep their bounded retry. A single slow source may therefore leave only an abstract. Inspect coverage before comparing speed.
- Keep `OPENALEX_API_KEY` in the local environment. An anonymous access denial means no key was sent. It does not establish why the service denied access. A denial with a configured key retains the existing authentication error. Neither case triggers credential bypass.
- Load CLI output with a JSON reader. Unicode escapes preserve paper text even when Windows redirects output through a legacy console encoding.

# Measurement plan

Read timing.json, gaps.json and optional verify.json from a single timed run. Match its session and job against jobs.sqlite3 in read-only mode. Use process durations for totals and the fast path's stage durations for attribution. Keep nested parser time and overlapping model work separate. Flag partial coverage and report the candidate count alongside speed.

For the optional probe, use the locked retrieval configuration, warm the local encoder once, then time passage encoding in batches matching PassageIndex. Compare document and passage counts before interpreting results. Use the same hardware, thread settings, inputs and pinned versions for repeat comparisons.

## Capture future timings

For an approved live demonstration, submit one job to a fresh database and set `$D`, `$S`, and `$J` to its directory, session ID and job ID. Run from the repository root in PowerShell 7. This example times worker startup through the Engine 4 decision. Check discovery through the API first if the worker pauses for clarification and exclude paused runs from comparisons.

```powershell
$env:PYTHONIOENCODING = 'utf-8'
$db = "$D/jobs.sqlite3"
$runArgs = @('--database', $db, '--session-id', $S, '--job-id', $J,
             '--storage', "$D/sources", '--vector-path', "$D/vectors")
$timer = [Diagnostics.Stopwatch]::StartNew()
python -m research_gap.jobs.worker --database $db --discover --once
if ($LASTEXITCODE) { throw 'Discovery failed' }
$discoverySeconds = $timer.Elapsed.TotalSeconds
python -m research_gap.gaps @runArgs > "$D/gaps.json"
if ($LASTEXITCODE) { throw 'Check discovery status and fast-path errors' }
$totalSeconds = $timer.Elapsed.TotalSeconds
@{discovery=$discoverySeconds; gaps=($totalSeconds - $discoverySeconds); total=$totalSeconds} |
    ConvertTo-Json | Set-Content -Encoding utf8 "$D/timing.json"
python -m research_gap.performance $D
```

For a timed verification run, include the verification command before stopping the timer and record its duration as `verify`. Keep the original `gaps` duration separate. The original baseline includes about 0.04 seconds outside the two processes.

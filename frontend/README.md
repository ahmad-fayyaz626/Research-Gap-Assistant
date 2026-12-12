# Lacuna research workspace

Run from the repository root with the project Python environment active and Node installed. Keep the configured OmniRoute gateway running for live jobs. The API and UI share http://127.0.0.1:8000. Do not start another worker or the discovery-only API for this dashboard.

```powershell
npm --prefix frontend ci
$env:PYTHONPATH = "src"
$env:OMP_NUM_THREADS = "4"
$env:MKL_NUM_THREADS = "4"
npm --prefix frontend start
```

After the first build, run `python -m research_gap.dashboard` from the root to serve the compiled app again. For frontend development run `npm --prefix frontend run dev` alongside the dashboard. The Vite proxy forwards /research to the dashboard. Model settings and credentials stay in Python's environment. Never add keys to Vite.

## Present the project

1. Pick **Artificial intelligence** to fill in the earlier research question. Review the disclosure and select **Start research** once. This makes real provider requests.
2. Follow the stage and activity log. Answer clarification if prompted. While papers are being processed, browse titles, pause the preview and save a paper. History reopens a session after you close the tab.
3. Show Findings, then open a supporting or conflicting source. Check its study, version and page. The matrix and graph show the final comparison. Coverage explains partial searches. Download the research report with the arrow in the tab bar.
4. For an offline demonstration open **Saved demo · M3** from history. Contrast it with **M4**, which ended uncertain. These two local runs only appear on machines with the corresponding saved folders. Archived claims and decisions are never rewritten.

## Operation

The local dashboard runs the discovery worker, gaps CLI and verification CLI in order. An empty candidate set ends before verification. The worker queue processes one job at a time. Keep the server running. Interrupted sessions can be resumed after restarting. Completed discovery failures require a new submission. Each live job owns a database, logs, sources and vectors under `.local/dashboard/`. Do not share these files publicly. The workspace has no multi-user authentication. Bookmarks stay in browser storage.

## Checks

Build first. Browser checks require Python Playwright with Chromium installed. All checks below use temporary data and simulated engine boundaries.

```powershell
$env:PYTHONPATH = "src;tests"
python -m unittest test_dashboard -v
python frontend/tests/browser.py
```

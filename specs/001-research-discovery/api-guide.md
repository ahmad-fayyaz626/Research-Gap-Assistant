# Engine 1 API guide and Engine 2 handoff

Engine 1 takes a research idea and returns a ranked list of unique studies with paper metadata, abstracts when available, and links to candidate sources. The API accepts and reports jobs. A separate worker plans searches, queries OpenAlex, CORE, and arXiv, and ranks the results using local embeddings.

## 1. Start the API and worker

Run these commands from the repository root in PowerShell with Python 3.11 or later. Install the dependencies once in your Python environment.

```powershell
python -m pip install -e ".[dev,discovery]"
New-Item -ItemType Directory -Force .local | Out-Null
python -m research_gap.jobs.api --database .local/engine1-handoff.sqlite3 --port 8001
```

For live discovery, configure an ignored `.env` file in the repository root. The worker also accepts environment variables from its terminal, which take precedence.

| Setting | Value or purpose |
| --- | --- |
| `RG_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` |
| `RG_EMBEDDING_REVISION` | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| `OPENALEX_API_KEY` | Your OpenAlex key for live provider checks |
| `CORE_API_KEY` | Your CORE key for live provider checks |
| `OMNIROUTE_API_KEY` | Optional restricted inference key for LLM query planning |
| `RG_OMNIROUTE_BASE_URL` | `http://127.0.0.1:20128/v1` for the local gateway |
| `RG_OMNIROUTE_MODELS` | Example approved route list is `chatgpt/gpt-6-luna,chatgpt/gpt-6.1-sol` |

The worker loads the embedding model from its local cache. If the pinned revision is missing, cache it once in the worker's Python environment.

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2', revision='1110a243fdf4706b3f48f1d95db1a4f5529b4d41')"
```

Leave the OmniRoute settings unset to use another configured planner or the keyword fallback. If you use OmniRoute, restrict the gateway key and fallback routes to approved models. All Astra variants and GPT-6.2 Sol are excluded. The configured planner can receive your idea and constraints, so use a public test topic for the live walkthrough. Keep your keys in local configuration. [Planner configuration and gateway checks](verification.md#use-omniroute-for-query-planning)

In a second terminal, from the repository root and in the same Python environment, start the worker against **the same database file**.

```powershell
python -m research_gap.jobs.worker --database .local/engine1-handoff.sqlite3 --discover
```

The worker waits for jobs. For a single run, submit a job first and add `--once` to the worker command. Use a fresh database filename when you want to avoid picking up older queued jobs.

## 2. Submit and poll in Postman

Use `http://127.0.0.1:8001` as the base URL. For JSON requests select **Body → raw → JSON**. You can also use Swagger UI at `/docs`.

1. Send `POST /research/jobs` with the body below. A valid request returns **202 Accepted**, both IDs, and a `Location` header. An empty idea or a reversed date range returns **422**. Dates and language can be omitted.

   ```json
   {
     "idea": "Early-exit neural networks for low-latency inference on edge devices",
     "date_from": "2020-01-01",
     "language": "en"
   }
   ```

2. Send `GET /research/sessions/{session_id}/jobs/{job_id}` using the `Location` path or the two IDs from that same submission. Poll until the job completes, fails, or requests clarification.
3. If `status` is `awaiting_clarification`, read `discovery.question`. Send `POST` to the same path with `/clarification` appended and a body such as `{"answer":"Focus on inference latency measured on mobile or embedded hardware."}`. On **202**, resume polling. A **409** means the job is no longer awaiting an answer.

| What you see | What to check |
| --- | --- |
| `404 Research job not found` | Copy the `Location` path again, remove any trailing newline, and check that you're polling the same API and database that accepted the submission. |
| `queued` stays unchanged | Check that the worker is running, points to the API's database file, and has the required model settings. |
| `completed` with `partial` coverage | Read `discovery.coverage` for each provider's pages, hits, and reasons. Any selected studies are available for handoff. |
| Fewer than 25 studies | The default target is 25. Check `discovery.shortfall`, `discovery.stop_reason`, and provider coverage. Provider hits can include repeats or ineligible records. |
| `failed` | Read the safe `error` field and, if present, the discovery coverage. |

Check `discovery.plans` for the queries used, `fallback` for keyword planning, and `served_model` for the recorded LLM identity. A returned paper count measures how many studies were selected. To measure relevance, manually label the top ten for a fixed topic and divide the number judged relevant by the number reviewed, recording how many were available.

## 3. Pass the shortlist to the next stage

Read `discovery.selected` from the completed job. The top-level `result` is reserved for the fixture worker. The list is in rank order. One item represents one study, which may contain both a preprint and a publication. [Discovery output schema](../../src/research_gap/discovery/contracts.py)

| Field | How the next stage uses it |
| --- | --- |
| `session_id`, `job_id` | Carry both from the job response so acquisition and analysis stay in the same run. |
| `discovery.selected[].id` | Preserve it as the study ID and count each study once, even if it has multiple versions. |
| `versions[]` | Each record has `source` and `work_id`. Combine them as `source:work_id` to identify that exact discovered version. Preserve the version suffix when present. |
| `scored_version_id`, `rank`, `score` | Keep these for traceability. The scored version is the version used for ranking. Acquisition records the exact version it can access, and evidence comes from that version's text. |
| `versions[].locations`, `versions[].abstract` | Locations are candidate source URLs. The abstract may be `null` and locations may be empty. Preserve these gaps when recording access. |
| `discovery.status`, `discovery.coverage` | Carry limitations forward, including partial coverage and empty shortlists. |

The next milestone is document acquisition and evidence retrieval. Start with a saved or frozen discovery result. Acquire legally accessible full text, or record abstract-only or metadata-only access as appropriate. Record access and parsing outcomes separately, and keep exact version, page or abstract location, and character offsets for each indexed passage. Engine 2 reads those session- and paper-scoped passages to build profiles with supported claims and explicit unknowns. These stages run in the same application and use shared data contracts. [Approved architecture](../../ARCHITECTURE.md) · [Roadmap](../../ROADMAP.md) · [Shared contracts](../../src/research_gap/contracts.py)

For the first integration check, use one study returned under two versions and one study with only an abstract. Verify that acquisition preserves one study ID per study and that each Engine 2 citation resolves to the exact source version and text. [Engine 1 verification](verification.md)

## 4. Run the offline checks

From the repository root, with dependencies installed, run the discovery acceptance test and the full regression suite. Both use controlled data and require no provider API keys.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -p test_workflow.py -v
python -m unittest discover -s tests -v
```

The workflow suite exercises clarification through the API, a durable worker result, partial provider coverage, and restart recovery. For a manual API and worker smoke test without live credentials, use the separate [fixture walkthrough](../000-local-job-lifecycle/verification.md). That smoke test validates job handling. Use the live walkthrough above to check the current provider configuration.

# SPEC-001 — Verification and handoff

Engine 1 is implemented and ready for Engine 2 handoff. Follow the [API guide](api-guide.md) to run the worker, test in Postman, and read the discovery shortlist. Document acquisition is the next milestone. A single live end-to-end run using all three current providers remains open.

## How Engine 1 works

```text
FastAPI saves the request → Separate worker claims the job
  → LangGraph: plan → search → group and rank → publish
                ↑                      ↓
                └── revise if sparse ──┘
  → SQLite saves the shortlist for polling and the document acquisition handoff
```

One idea produces one shortlist across three providers. The planner proposes search phrases or a clarification question. The controller chooses destinations, keeps user filters intact, and checks the shared budget before dispatch. Opaque provider responses stay behind adapters. The ranker compares the original idea with available titles and abstracts. Recognition of a preprint and published version uses source identifiers, with ambiguous relationships kept separate.

Each external attempt is reserved in SQLite before dispatch. A successful page is committed with its query, provider, and cursor. On restart, the graph can replay decisions from the journal without repeating settled calls. An interrupted call stays visible and charged to the attempt budget. A fresh retry needs another slot. Restart with the same worker configuration, including the model and embedding revision.

The result includes exact source and version references, access links, provider coverage, exclusions, and selection reasons. Discovery does not start acquisition or increment its study counters. A completed job may have partial literature coverage. The browser should use the coverage field to explain what the search actually examined.

## Code map

| File | Responsibility |
| --- | --- |
| `src/research_gap/discovery/contracts.py` | Request limits, normalized paper fields, search provenance, ranked studies, and the output for acquisition. |
| `src/research_gap/discovery/planner.py` | Model interface, OmniRoute, Groq, and Ollama adapters with locally validated proposals, and approved keyword fallback. |
| `src/research_gap/discovery/providers.py` | Three adapters, pagination, error translation, request timeouts, and bounded response parsing. |
| `src/research_gap/discovery/ranking.py` | Date and language eligibility, DOI and arXiv identity, stable grouping, and local embedding ranking. |
| `src/research_gap/discovery/repository.py` | Durable request, attempt reservations, page commits, and job result publication. |
| `src/research_gap/discovery/workflow.py` | LangGraph routing and the application rules for retries, fairness, clarification, and refinement. |
| `src/research_gap/jobs/` | Existing worker and FastAPI entry points, polling, submission, and clarification. |
| `src/research_gap/contracts.py` | Shared session and language-code validation used by intake and discovery. |
| `tests/discovery/` | Provider fixtures, synthetic ranking data, offline behavior tests, and opt-in model and provider checks. |

## Checks

On 2026-12-09, `python -m unittest discover -s tests -v` with `PYTHONPATH` set to `src` passed all **56 offline tests**. The targeted command from the API guide, `python -m unittest discover -s tests -p test_workflow.py -v`, also passed all **16 workflow tests**. These checks cover API and worker lifecycle, clarification, provider rate limits and partial coverage, ranking, and replay after interruption. Two saved live jobs used an OmniRoute model plan and returned 25 studies each with partial coverage. Those jobs predate the replacement of Semantic Scholar with CORE. The separate CORE and arXiv checks below provide live adapter evidence. Live relevance on a held-out set remains unmeasured.

| Requirement | Evidence |
| --- | --- |
| RD-01–03 | Tests cover invalid intake, filtered searches, a revised query after sparse results, explicit fallback, and all three initial search attempts before retries. |
| RD-03, RD-08 | Tests rotate partial outages, distinguish all-source failure from empty success, respect retry delays, preserve successful pages, and stop repeated cursors. |
| RD-04–07 | Tests cover missing metadata, date precision, confirmed version grouping, retained source identities, stable ordering, and targets of 20, 25, and 30. |
| RD-09 | Tests cover replay of committed pages, bounded retry of unresolved attempts, clarification through the API, and the persisted result returned by the normal worker. |

The offline suite passed **37 tests**, including the prior milestones. A local run of the cached `sentence-transformers/all-MiniLM-L6-v2` revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` scored Precision@5, @10, and @20 of **1.00** on the small synthetic pool. The deliberately mixed synthetic provider order scored **0.20, 0.60, and 0.80**. This is a wiring and ranking sanity check. Ranking quality on a held-out set of real research topics remains unmeasured.

Separate live probes for OpenAlex, Semantic Scholar, and arXiv all returned connection errors from this environment. The Ollama adapter was tested with mocked HTTP responses. A live local model run was unavailable here.

On 2026-12-07, after aligning the arXiv query with the manual, reran `python -m unittest discover -s tests -v` with `PYTHONPATH` set to `src`. All **39 offline tests** passed. The targeted live command below also passed when run with network access. It sent the public query `all:electron` over HTTPS and printed `arxiv: parsed 1 records`. This verifies a single live page through the adapter. It does not verify live pagination or a full discovery job.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + [IO.Path]::PathSeparator + (Resolve-Path tests).Path
python -m discovery.provider_smoke --provider arxiv
```

## Reproduce

CORE replacement check: `python -m unittest discover -s tests -q` with `PYTHONPATH` set to `src` passed **56 offline tests**, covering Bearer authentication, offset paging, missing metadata and keys, and continuation with OpenAlex and arXiv. Four saved results with Semantic Scholar coverage also loaded successfully from the local review database.

Live CORE check: an authenticated `Core.fetch` request for the public topic `edge inference latency` returned HTTP 200 and parsed one record. A separate disposable API → worker → SQLite → poll run with one live CORE page, fixture responses for the other two sources, keyword planning, and local embeddings finished with one CORE hit and one selected CORE study. The local API on port 8001 was restarted and its schema now includes `core`.

Set `CORE_API_KEY` in the ignored repository-root `.env`. After adding a key, run this from the repository root in PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + [IO.Path]::PathSeparator + (Resolve-Path tests).Path
python -m discovery.provider_smoke --provider core
```

Restart the API and discovery worker before submitting a new job. In the new result, coverage is under `discovery.coverage.core`. Existing jobs retain their original provider coverage.

Local configuration check: `python -m unittest discover -s tests -q` with `PYTHONPATH` set to `src` passed **53 offline tests**, including worker startup with a test `.env` and a process environment override. `git check-ignore -- .env` confirmed the local file is ignored, and `git ls-files -- .env` confirmed it isn't tracked. This check did not make an authenticated OmniRoute request.

Planner prompt regression: with `PYTHONPATH` set to `src`, `python -m unittest discover -s tests -q` passed **52 offline tests**. The revision receives the prior query and pooled coverage counts, keeps explicit date filters, and discards provider-specific query syntax before dispatch. Query relevance from a live model was not scored. For a live comparison, repeat the same topic with the same model and provider settings, then compare the queries and manually labeled Precision@10.

OmniRoute verification on 2026-12-09: `python -m unittest discover -s tests -q` with `PYTHONPATH` set to `src` passed **51 offline tests**. Tests covered pre-dispatch model exclusions, local provider-specific routes, bounded retries on allowed models, usage accounting, and keyword fallback after an unexpected served model, including replay. The local gateway responded to a route probe without credentials. No live model inference or dashboard policy change was performed.

Groq adapter verification: `python -m unittest discover -s tests -q` with `PYTHONPATH` set to `src` passed all 46 offline tests. Mocked requests verified bearer authentication, the configured model, the completion cap, usage reporting, and safe handling of malformed responses and rejected credentials. The suite also verified that oversized prompts are rejected before dispatch. No live Groq request was made.

Keyword fallback regression: `python -m unittest discover -s tests -q` with `PYTHONPATH` set to `src` passed all 43 offline tests. The fake-news fixture sent `fake news detection social media` to all three adapters. Additional cases preserved `machine learning versus deep learning without labels`, retained arXiv terms past word 14, and reported an oversized query without sending a truncated request. Live relevance was not measured for this change.

After typing the ranking-stage result as LangGraph `State` in `workflow.py`, reran `python -m unittest discover -s tests -q` with `PYTHONPATH` set to `src`. All 39 offline tests passed. This check covered the code change without contacting live providers.

From the repository root in PowerShell:

```powershell
python -m pip install -e ".[dev,discovery]"
python -m unittest discover -s tests -v
```

For the optional quality check, set `RG_EMBEDDING_MODEL` and `RG_EMBEDDING_REVISION` to locally available weights. The ranker loads only local files. Set `PYTHONPATH` to `tests` when running the opt-in verification modules:

```powershell
$env:RG_EMBEDDING_MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
$env:RG_EMBEDDING_REVISION = '1110a243fdf4706b3f48f1d95db1a4f5529b4d41'
$env:PYTHONPATH = (Resolve-Path tests).Path
python -m unittest discovery.model_quality -v
python -m discovery.provider_smoke
```

Set provider keys through the backend environment where available. For live discovery, start the API against a local SQLite path and run the separate worker against the same path. Set `GROQ_API_KEY` in the worker terminal to select Groq. `RG_GROQ_MODEL` optionally overrides the default `openai/gpt-oss-20b`. Without a Groq key, `RG_OLLAMA_MODEL` selects a local Ollama model. With neither planner configured, the worker records keyword fallback. Groq receives the idea, its constraints, clarification answer, and planning summary. It proposes queries and does not rank papers. Search requests send terms to the three literature providers, and embeddings run locally. This worker uses its time budget for model and provider dispatch. The local ranking computation is tracked in elapsed time and runs in process.

After setting the Groq key, submit a **new** job and check `discovery.model` for the `groq:` prefix. A plan with `fallback: false` confirms a model proposal was used. See the [Groq API reference](https://console.groq.com/docs/api-reference).

### Use OmniRoute for query planning

In OmniRoute, create a restricted inference key for this project. Allow only concrete model IDs you approve, exclude all Astra variants and GPT-6.2 Sol, disable auto combos for the key, and leave forced-model routing unset. Check the gateway's aliases and automatic fallback settings as well. No gateway fallback usable by the research key should target an excluded model. If gateway settings cannot guarantee that boundary, use an instance with only approved models. Python blocks the requested model before dispatch and rejects unexpected response identities, but it cannot undo a request the gateway has already rerouted. See the [OmniRoute v3.8.55 API reference](https://github.com/cheaper-inference/OmniRoute/blob/release/v3.8.55/docs/reference/API_REFERENCE.md#api-key-permissions).

The discovery worker reads a local `.env` from the directory where you launch it. Run it from the repository root. Put `OMNIROUTE_API_KEY`, `RG_OMNIROUTE_BASE_URL`, `RG_OMNIROUTE_MODELS`, and the two local embedding settings there. Git ignores `.env`. Existing environment variables take precedence. To set a key for only the current terminal instead, use this masked prompt:

```powershell
$secret = Read-Host 'OmniRoute API key' -AsSecureString
$env:OMNIROUTE_API_KEY = [System.Management.Automation.PSCredential]::new('omniroute', $secret).GetNetworkCredential().Password
Remove-Variable secret
$env:RG_OMNIROUTE_BASE_URL = 'http://127.0.0.1:20128/v1'
$env:RG_OMNIROUTE_MODELS = 'chatgpt/gpt-6-luna,chatgpt/gpt-6.1-sol'
```

OmniRoute takes priority over direct Groq and Ollama. The list is optional. Its default is the five allowed ChatGPT models from the dashboard. Order sets the primary model and the retry order, subject to the existing job budget. Other approved direct `provider/model` IDs may be added. The worker sends the idea, constraints, clarification answer, and planning summary to the local gateway for forwarding. It requests no prompt logging, memory, or cache at the gateway. The ranking model still runs locally.

Restart the worker with the embedding variables set, keep the API on the same database, and submit a **new** Postman job. Start with a public topic and check `discovery.plans[0].fallback` and `discovery.plans[0].served_model`. Validate the route and fallback in the gateway's call metadata before using private research ideas.

```powershell
python -m research_gap.jobs.api --database .local/research.sqlite3
# In another terminal, after submitting a job as in the Milestone 2 walkthrough:
python -m research_gap.jobs.worker --database .local/research.sqlite3 --discover --once
```

Provider references: [OpenAlex pagination](https://help.openalex.org/api/paging/), [CORE API key registration](https://core.ac.uk/services/api), [CORE API v3](https://api.core.ac.uk/docs/v3), [arXiv API manual](https://info.arxiv.org/help/api/user-manual.html), and [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs).

### 2026-12-11 · RD-05 amended · Exact title-and-author matches merge

- **Approval.** The owner approved the change after a live decision-first run, in which CORE copies (no DOI) of arXiv and DOI papers took 5 of 25 shortlist slots.
- **Rule.** `study_groups` now merges versions that have an identical normalized title and an identical set of author surnames, unless their DOIs or arXiv IDs conflict. Different, partial or missing authors, or conflicting identifiers, are still only flagged.
- **Test.** `tests/discovery/test_ranking.py::test_exact_title_and_author_set_merge_unlinked_copies_but_nothing_looser`. The full suite passes (429 tests).
- **Live result** (run 3, see the [decision-first log](../platform/decision-first/verification.md)): 0 duplicate titles on the shortlist, 8 multi-version studies, 3 ambiguous pairs still flagged.

### 2026-12-11 · RD-12 · Preprint records

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest discover -s tests
```

- **Tests.** `tests/discovery/test_providers.py::test_arxiv_id_lookup_uses_one_id_list_request_and_skips_unknown_ids`; `tests/discovery/test_workflow.py::test_shortlisted_arxiv_ids_gain_their_arxiv_record_in_one_replayable_lookup`, `test_a_timed_out_arxiv_lookup_is_retried_once`, `test_an_arxiv_retry_after_is_honoured_only_within_the_budget`. The last test found that the lookup's error event dropped arXiv's `Retry-After`; fixed. Full suite: 447 tests, 4 skipped, no failures.
- **Live.** Run 6: both attempts of an 8 s request timed out. Run 7: 2 attempts timed out (a direct probe returned HTTP 429). Runs 8 and 9: one successful request for 9 IDs; 9 shortlisted studies gained their arXiv record, and the decisive studies' arXiv PDFs were acquired (2 and 3 of 3 full texts, against 1 of 3 in runs 6 and 7).

### 2026-12-12 · RD-12 backoff after HTTP 429 without Retry-After

- **Change.** A lookup refused with HTTP 429 and no `Retry-After` waits a fixed 10 s (`ARXIV_BACKOFF`) before its one retry, under the same budget rule.
- **Why.** Live run 10 (2026-12-11, `.local/live-df10-2026-12-11`): the first lookup attempt received HTTP 429 after 11 s; the retry left 0.7 s later, because spacing counts from the start of the previous request, and was refused again. With no arXiv record, the arXiv-only studies had no PDF route: 1 of 3 full texts (3 other tries returned HTTP 403).
- **Rejected alternative.** Using the arXiv PDF that OpenAlex lists for a merged work (e.g. `https://arxiv.org/pdf/2305.14094` on `openalex:W4387870017`, a conference paper). The PDF is the arXiv preprint, not that version; acquisition must record the exact version it reads (api-guide; developer-guide).
- **Commands.**

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest tests.discovery.test_workflow
.venv\Scripts\python -m unittest discover -s tests
```

- **Tests.** `test_an_arxiv_retry_after_is_honoured_only_within_the_budget` gains a third case: a `rate_limited` error with no delay waits exactly 10 s, then succeeds on attempt 2. 19 workflow tests pass; full suite 449 tests, 4 skipped, no failures.
- **Live.** Runs 11 and 12: the lookup succeeded on the first attempt (12 records each), so the backoff was not exercised live. arXiv's 429s are intermittent (runs 7 and 10 of 12); the backoff improves the odds but cannot guarantee a record.

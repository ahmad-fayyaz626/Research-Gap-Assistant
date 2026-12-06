# SPEC-001 — Verification and handoff

The offline implementation is ready for team review. The live smoke check remains open. Document acquisition is the next milestone after review.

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
| `src/research_gap/discovery/planner.py` | Model interface, Ollama's schema-validated response adapter, and approved keyword fallback. |
| `src/research_gap/discovery/providers.py` | Three adapters, pagination, error translation, request timeouts, and bounded response parsing. |
| `src/research_gap/discovery/ranking.py` | Date and language eligibility, DOI and arXiv identity, stable grouping, and local embedding ranking. |
| `src/research_gap/discovery/repository.py` | Durable request, attempt reservations, page commits, and job result publication. |
| `src/research_gap/discovery/workflow.py` | LangGraph routing and the application rules for retries, fairness, clarification, and refinement. |
| `src/research_gap/jobs/` | Existing worker and FastAPI entry points, polling, submission, and clarification. |
| `src/research_gap/contracts.py` | Shared session and language-code validation used by intake and discovery. |
| `tests/discovery/` | Provider fixtures, synthetic ranking data, offline behavior tests, and opt-in model and provider checks. |

## Checks

| Requirement | Evidence |
| --- | --- |
| RD-01–03 | Tests cover invalid intake, filtered searches, a revised query after sparse results, explicit fallback, and all three initial search attempts before retries. |
| RD-03, RD-08 | Tests rotate partial outages, distinguish all-source failure from empty success, respect retry delays, preserve successful pages, and stop repeated cursors. |
| RD-04–07 | Tests cover missing metadata, date precision, confirmed version grouping, retained source identities, stable ordering, and targets of 20, 25, and 30. |
| RD-09 | Tests cover replay of committed pages, bounded retry of unresolved attempts, clarification through the API, and the persisted result returned by the normal worker. |

The offline suite passed **37 tests**, including the prior milestones. A local run of the cached `sentence-transformers/all-MiniLM-L6-v2` revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` scored Precision@5, @10, and @20 of **1.00** on the small synthetic pool. The deliberately mixed synthetic provider order scored **0.20, 0.60, and 0.80**. This is a wiring and ranking sanity check. Ranking quality on a held-out set of real research topics remains unmeasured.

Separate live probes for OpenAlex, Semantic Scholar, and arXiv all returned connection errors from this environment. The Ollama adapter was tested with mocked HTTP responses. A live local model run was unavailable here.

## Reproduce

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

Set provider keys through the backend environment where available. For live discovery, start the API against a local SQLite path and run the separate worker against the same path. The optional `RG_OLLAMA_MODEL` setting selects an installed local Ollama model. Without it, the worker records keyword fallback. Search requests send terms to the three literature providers. The local planner receives the idea, its constraints, and search summary data. This worker uses its time budget for model and provider dispatch. The local ranking computation is tracked in elapsed time and runs in process.

```powershell
python -m research_gap.jobs.api --database .local/research.sqlite3
# In another terminal, after submitting a job as in the Milestone 2 walkthrough:
python -m research_gap.jobs.worker --database .local/research.sqlite3 --discover --once
```

Provider references: [OpenAlex pagination](https://help.openalex.org/api/paging/), [Semantic Scholar Academic Graph API](https://api.semanticscholar.org/api-docs/graphs), [arXiv API manual](https://info.arxiv.org/help/api/user-manual.html), and [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs).

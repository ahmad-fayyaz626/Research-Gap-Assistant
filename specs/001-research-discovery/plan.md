# Engine 1 — Research Discovery implementation plan

**Status:** Implemented for offline review. The [verification record](verification.md) has the actual file map, commands, and live checks still open. Target 25 unique studies by default (configurable from 20 to 30 inclusive), ask for clarification when interpretations would materially change the corpus, and use a labelled keyword fallback after planner retries are exhausted.

## Delivery boundary

The model-planning prompt preserves the topic and must-have qualifiers in every query. It requests a primary academic phrase and additional phrases only for distinct facets or synonyms. On revision, the planner sees pooled result counts and prior queries so it can try new terminology without dropping the study scope. Provider syntax and date or language filters are applied by the application.

Use the local OmniRoute gateway when `OMNIROUTE_API_KEY` is set. The discovery worker loads the repository-root `.env` at startup. Existing process environment variables take precedence. The worker selects from an ordered list of concrete provider/model IDs, rejects Astra and GPT-6.2 Sol before sending an idea, and assigns each retry to an allowed model within the existing budget. Use a restricted gateway key and exclude the same models from gateway-side aliases and fallback routes. The gateway receives the same planning context as the hosted Groq adapter.

Groq is an optional hosted query planner selected by `GROQ_API_KEY`. Configure its model with `RG_GROQ_MODEL` (default `openai/gpt-oss-20b`). Use the existing model attempt journal, validated proposal contract, and keyword fallback. Preserve local Ollama configuration for existing users. Choosing Groq sends the research idea, explicit constraints, clarification answer, and planning summary to Groq.

Keyword fallback uses one query from the cleaned research idea. It removes common request openings and grammatical filler words, preserves repeated words in different phrases and terms such as `without` and `versus`, and rewrites a small set of leading action verbs as search terms such as `detection`. It skips repeat queries and reports an oversized keyword query explicitly instead of cutting off its tail.

For the worker integration, keep the existing fixture mode and add an explicit discovery mode. Use the same session and job IDs, a SQLite record for each reserved external attempt, and a separate discovery result. Use a configurable Ollama model as the first planner backend and a configured, locally cached Sentence Transformers model for ranking. When the planner is unavailable, apply the approved keyword fallback and disclose it. The offline suite substitutes model responses and scoring without requiring model downloads.

Implement a discovery stage callable by the local worker. It accepts a session-bound request and returns a durable, ranked selection for acquisition. The active adapters are OpenAlex, CORE, and arXiv. Each adapter implements the same contract. Merge their usable records into a single study pool. CORE reads `CORE_API_KEY`, uses work search, and retains access links while discarding full text from the search payload. Date and language eligibility are checked locally. Older saved Semantic Scholar results remain readable.

The [roadmap](../../ROADMAP.md) places research contracts, frozen fixtures, and the local job lifecycle before worker integration. The repository currently contains design documents. Develop and test discovery against frozen responses for all three providers, a test job context, and temporary SQLite first. Bind it to the real job runner when that prerequisite exists. FastAPI endpoints, browser polling, document downloads, passage indexing, and the critic belong to their respective milestones. [Architecture](../../ARCHITECTURE.md)

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | SQLite transactions and unique constraints, stable identifiers, date validation, elapsed-time measurement, and test clocks. |
| Pydantic | Validate requests, model proposals, search outcomes, and published results at boundaries. |
| LangGraph | Route planning, clarification, search, revision, and finalisation inside the worker. Share the job's committed state on resume. |
| HTTPX | Call the three sources with independent timeouts. Use its mock transport for deterministic adapter tests. |
| Sentence Transformers | Embed the original objective and available title/abstract locally. Pin the model revision and ranker configuration for repeatable evaluation. |
| Configured LLM adapter | Supply structured proposals and tool calling through the project's model interface. Choose any backend-specific SDK when the first backend is selected. |
| pytest | Run unit, SQLite integration, frozen workflow, local-model quality, and opt-in live connectivity checks. |

Use the following paths if implementation starts in the current documentation-only tree. Reuse equivalent shared modules if earlier milestones establish them first.

```text
pyproject.toml                         dependency groups, package discovery, pytest markers
src/research_gap/
  discovery/
    contracts.py                       request, decisions, records, results, provider interface
    planner.py                         interpretation, clarification, revision, fallback
    providers.py                       OpenAlex, CORE, and arXiv requests, pagination, and record mapping
    normalize.py                       metadata, dates, identifiers, eligibility
    identity.py                        study/version grouping and match audit
    ranking.py                         representation, relevance scoring and selection
    repository.py                      session-scoped SQLite persistence and atomic page commits
    workflow.py                        LangGraph routes and worker entry point
  models/                              shared model interface and first configured adapter
  jobs/                                shared job context, progress, checkpoint and budget operations
tests/discovery/
  fixtures/                            frozen pages, query scripts, labels, expected study groups
  test_*.py                            focused checks listed in tasks.md
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| DiscoveryRequest | Session ID, job ID, original idea, optional explicit dates/language, evaluation settings, target, and remaining resource limits. Reject empty ideas, reversed dates, and out-of-range targets before any external call. Apply English for initial evaluation and preserve user constraints. |
| PlanDecision | Original objective, explicit constraints, inferred concepts, and either a focused clarification question, proposed queries, or a stop reason. Each query carries an ID, terms, facet, and applicable filters. A revision records its parent and the observed coverage or relevance problem. |
| SearchPage | Provider, query ID, actual filters, request cursor, retrieval time, hits, next cursor, and completion/error detail. A successful empty page is valid. Retain the source identity of each hit and its query membership. |
| PaperVersion / Study | Provider work ID or traceable external identifier, normalized DOI, title, authors, date and precision, language, venue, publication type, review status, abstract, access locations, and explicit version links where available. Unknown fields remain nullable. Group versions under a stable study ID; record identity evidence and ambiguous matches. |
| RankedStudy | Study ID, contributing versions, exact version scored, rank, similarity, fields used, ranker/model revision, limitations, and source locations for acquisition. Excluded records carry reasons. |
| DiscoveryResult | Session/job IDs, objective and query history, ordered shortlist, exclusions, coverage, usage, and stop reason. Record attempted queries, completed pages, hits, errors, and truncation per source. Count pooled distinct records, studies, and selections separately. Track coverage as complete, partial, or failed independently of target shortfall. Clarification is a paused state with a question. |

## Execution and persistence

1. **Plan.** Validate input and separate inferred terms from explicit constraints. Submit the idea and permitted context to the configured model. Check the structured response before dispatch. Pause on material ambiguity; persist the question and resume after the worker receives the user's answer. If the planner fails after bounded retries, retain hard filters and search with deterministic terms from the original idea. Surface the fallback in the result.
2. **Search and observe.** Dispatch the initial search to OpenAlex, CORE, and arXiv before giving a source further pages or retries. Schedule each source independently so a rate-limited adapter cannot block healthy ones. Enforce the shared call and elapsed-time limits throughout. Record a reason if a limit prevents initial dispatch. Track pagination, duplicate requests, and retry delays by provider and query. Inspect pooled unique yield and topical relevance before revising the query or stopping.
3. **Normalize and group.** Map provider-specific fields, including reconstructible abstract text, into version records. Preserve original date precision. Enforce constraints on each version locally when needed; exclude unverified matches from the confirmed selection. Resolve namespaced provider IDs, DOI aliases, verified external IDs, and explicit preprint/publication links across all three sources. Preserve distinct versions and every query membership. Similar titles/authors alone create a review flag. Use stable identity keys and deterministic group representatives.
4. **Rank and select.** Compare eligible versions' titles and available abstracts to the original objective with local cosine similarity. Proposed study score is the highest eligible version score; retain its version ID. Sort by descending score, then stable study ID, with a stable version-ID tie break inside a study. Exclude confirmed off-topic, untraceable, or unrankable records with reasons. Select up to the target, keeping title-only results identifiable. Calibrate relevance using labelled examples before adopting a numerical cutoff. Selection leaves acquisition counters untouched.
5. **Commit and recover.** Scope every read/write by session and job membership. Key query pages by run, provider, query, and page token; key hits by page and source identity (or page position for invalid hits). In one SQLite transaction, record the page outcome, memberships, usage settlement, and next checkpoint. Reserve budget and record each external attempt before dispatch. Reuse committed responses after restart. A crash after dispatch can leave an unknown charge: retain the reservation, mark the attempt unresolved, and reserve separately for a bounded retry. Finish by atomically publishing one ordered selection and its coverage summary.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Timeout, rate limiting, temporary service error | Retry with bounded backoff. Respect provider retry guidance and remaining deadline. Keep earlier committed pages. |
| Invalid credentials or permanent request rejection | Stop that request without repeating it. Surface a redacted, actionable error. Keep other adapters running. Preserve a source-specific error and mark aggregate coverage partial if any source returned a successful page. |
| Malformed page or individual record | A malformed envelope is a provider error. Skip or partially normalize malformed items with recorded reasons; preserve valid siblings. |
| Missing metadata or unavailable local ranker | Missing DOI or abstract permits provider-ID or title-only processing. Missing required constraint evidence excludes that version. If ranking cannot run, retain search progress and report a stage error; never publish an apparently ranked list. |
| All sources unavailable | When all three fail before returning any successful page, record failed discovery with each cause. Three successful empty searches produce a complete, empty result. Any successful page, even an empty one, combined with an outage gives partial coverage. |
| Empty result, shortfall, or exhausted budget | Report the actual selection and reason. Completed empty queries remain distinguishable from incomplete searches, even when both select zero. |

Progress events expose stage, counts, and limits to the job runner. Log provider/model identity, elapsed time, call counts, token use, and estimated cost when available. Store sensitive research text only in scoped artifacts as required. Keep credentials and private request content out of ordinary logs. The configured model may receive the idea, constraints, and planning observations. OpenAlex, CORE, and arXiv receive search terms and applicable filters.

## Testing and verification

Use frozen responses for all three providers, including a shared study with three provenance records. Rotate outages across adapters. Build a pooled fixture with more than 30 eligible studies plus distractors, partial dates, abstract gaps, linked versions, and ambiguous identities. Annotate expected relevance and study groups before comparing rankers. Use a fake clock, controlled planner, fixed embeddings, mocked HTTP, and temporary databases for offline tests. Run a separate quality check with a pinned local model and team labels. Report Precision@K and the number returned when fewer than K studies qualify. Check ranking quality against each source’s native order on its labelled subset. Keep live results outside the frozen experiment.

**Planned commands** from the repository root in PowerShell, after the package and tests exist:

```powershell
python -m pip install -e ".[dev]"
python -m pytest tests/discovery -m "not live and not model" -q
python -m pytest tests/discovery/test_ranking_quality.py -m model -q -s
python -m pytest tests/discovery/test_providers_live.py -m live -q
```

The model check uses the pinned weights already available locally. The live check exercises all three adapters separately using configured access and a bounded request budget. It verifies connectivity and response shape; it must tolerate changing result order. Individual offline checks and the worker integration gate are mapped to tasks in [tasks.md](tasks.md).

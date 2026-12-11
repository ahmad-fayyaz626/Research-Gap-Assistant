# P2 — Backend API

**Status:** Not started. The decision-first amendment below was approved by the owner on 2026-12-12.

## Decision-first amendment (approved 2026-12-12)

The fast path's main output is one `DecisionResult` (`research_gap.gaps.contracts`), so `DashboardReport` should carry it first.

- **Verdict.** `verdict` (`not_novel`, `gap_established`, `gap_tentative`, `insufficient_evidence`) and `evidence_tier` (`verified`, `abstract`).
- **Answer.** The `counterexample` (title, matched facets, explanation, quotes, and its check with quotes and pages), or the decision `candidates`.
- **Literature gaps.** `gaps` (up to 5 bundles with claim, rationale, question, attribution, strength, scope notes, and cited evidence IDs).
- **Coverage.** Screened and unscreened studies.
- **Usage.** Per-stage `stages` usage (calls, tokens, seconds).

`GET /research/sessions/{session_id}/jobs/{job_id}/report` reads the stored result through the strategy ledger. It makes no model call (BA-07). Citation endpoints resolve Engine 3 evidence IDs, verified claim citations or abstract spans, to study, version, page or abstract location, offsets and quote.

## Start here

The Backend API extends [src/research_gap/jobs/api.py](../../../src/research_gap/jobs/api.py) so the [React/TypeScript frontend](../frontend/spec.md) can submit full research runs, poll multi-stage progress, submit clarification answers, and query complete or partial research dashboards—including click-through passage citation resolution—strictly scoped by `session_id`. It performs no external provider calls, PDF downloads, or LLM inference inside HTTP request handlers.

1. [Milestone 2](../../000-local-job-lifecycle/spec.md) and [Milestone 3](../../001-research-discovery/spec.md) define `POST /research/jobs`, `GET /research/sessions/{session_id}/jobs/{job_id}`, and `POST .../clarification`.
2. This package extends the API read layer once [Workflow Orchestration](../workflow-orchestration/spec.md) and Engines 2–5 persist their SQLite artifacts. Start with the [task list](tasks.md) and use the [plan](plan.md) for endpoint schemas and read-model SQLite queries.
3. [Frontend](../frontend/spec.md) consumes these typed endpoints strictly from localhost.

**Outcome.** Expose every research output, coverage caveat, graph/matrix projection, candidate revision, decision, passage citation, model data-flow disclosure, and usage breakdown over clean, session-isolated FastAPI endpoints without breaking existing clients.

## Scope and boundaries

This package supports Milestone 8 in the [roadmap](../../../ROADMAP.md). Follow [ARCHITECTURE.md](../../../ARCHITECTURE.md) for session scoping, non-blocking transport separation, local-only binding, safe error messages, and untrusted-data handling.

| Boundary | Responsibility |
| --- | --- |
| Frontend / CLI → FastAPI | Submit `SubmitResearch` (optional `mode`), answer clarifications, read pre-run runtime disclosure config, poll `JobView`, and fetch reports/passages/studies. |
| FastAPI → SQLite reporting layer | Validate path/query/body shapes via Pydantic, query SQLite read-only under `session_id`, and assemble `DashboardReport` and `PassageDetail`. |
| FastAPI → Worker | Coordinate exclusively via SQLite job state (`queued`, `running`, `awaiting_clarification`, `completed`, `failed`); zero synchronous model or provider calls in handlers. |

## Inputs and outputs

**Inputs.** Validated JSON payloads (`SubmitResearch`, `ClarificationAnswer`) and path parameters (`session_id`, `job_id`, `passage_id`, `study_id`).

**Outputs.** Typed Pydantic JSON responses:

- Backward-compatible `JobIds` (`202 Accepted`), `JobView` (live stage, step progress, coverage, and summary counters), and clarification acknowledgement (`202`).
- `DashboardReport` containing search timestamp, `final_corpus_id`, `InferenceDisclosure`, coverage breakdown (`attempted_studies`, `analyzed_studies`, `abstract_only_studies`, `metadata_only_studies`, `failed_studies`, per-provider coverage), ranked studies, comparison matrix, NetworkX graph nodes/edges, candidate gaps, revision timelines, critic decisions, limitations, and resource usage.
- `PassageDetail` resolving `passage_id` to exact `Study`, `PaperVersion` (`kind`, `peer_reviewed`, provider refs), `SourceDocument` (`availability`, `parsing`), `page` (or `None` for abstract), character `start`/`end`, verbatim `quote`, and bounded surrounding page/abstract snippet.
- `RuntimeConfigView` exposing non-secret model/embedder disclosure and study ceilings before job submission.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| BA-01 | Preserve exact behavior and status codes of existing routes (`POST /research/jobs` -> `202`, `GET /research/sessions/{session_id}/jobs/{job_id}` -> `200`/`404`, `POST .../clarification` -> `202`/`404`/`409`). Keep `mode` optional on `SubmitResearch` defaulting cleanly for existing callers. |
| BA-02 | Enforce `session_id` ownership on every read and write route. Verify both `session_id` and target resource (`job_id`, `study_id`, `passage_id`) belong together in SQLite before returning data; return uniform `404` on unknown or cross-session IDs without leaking existence. |
| BA-03 | Provide `GET /research/sessions/{session_id}/jobs/{job_id}/report` returning the full `DashboardReport` for completed jobs and committed earlier-stage projections (with explicit partial/in-progress markers) for running or partial jobs. |
| BA-04 | Provide `GET /research/sessions/{session_id}/passages/{passage_id}` returning exact citation traceability (`PaperVersion`, `SourceDocument`, `page` or `Abstract`, offsets, verbatim `quote`, and bounded context snippet) and `GET /research/sessions/{session_id}/studies/{study_id}` returning all linked versions, availability/parse outcomes, and extracted `PaperProfile`. |
| BA-05 | Provide `GET /research/meta/config` returning non-secret runtime defaults (configured model backend identity, local vs hosted flag, pinned local embedder identity, provider list, and study caps) so the UI can display data-flow disclosure before submission. |
| BA-06 | Bind Uvicorn to `127.0.0.1` by default, restrict CORS strictly to configured local UI origins (`http://127.0.0.1:5173`, `http://localhost:5173`), serve JSON only, strip secrets/credentials from all config and error payloads, and return safe error messages without tracebacks. |
| BA-07 | Keep all FastAPI routes strictly fast and SQLite-only: never invoke external academic APIs, download PDFs, load embedding weights, or call LLMs inside HTTP request handlers. |

## Acceptance criteria

Exercise these cases via FastAPI `TestClient` against a populated multi-session SQLite database (with partial runs, `edge-latency-v1`-equivalent artifacts, and simulated secrets in env vars).

| Case | Observable result |
| --- | --- |
| Backward compatibility (`BA-01`) | Existing Milestone 2 (`test_job_lifecycle.py`) and Milestone 3 (`test_workflow.py` API clarification test) pass unmodified. |
| Cross-session isolation (`BA-02`) | Requesting session A's `/report`, `/studies/{id}`, or `/passages/{id}` using session B's `session_id` returns `404` with generic detail. |
| Citation resolution (`BA-04`) | `GET /passages/{passage_id}` for `known-counterexample` returns `followup-v1`, `page=1`, `start=0`, `end=87`, verbatim quote, and surrounding snippet. |
| Partial-run & mid-run reports (`BA-03`, `BA-05`) | Requesting `/report` while a job is paused after Engine 3 returns `200` with studies, coverage, matrix, and graph populated, later stages `None`, and partial/in-progress status flagged. |
| Secret & CORS safety (`BA-06`, `BA-07`) | Even when `OPENALEX_API_KEY`, `CORE_API_KEY` or the OmniRoute key are set in environment variables, `GET /research/meta/config` and error responses never emit keys; non-localhost CORS origins are denied. |

## Proposed defaults

1. **Localhost binding & CORS.** Bind `127.0.0.1:8000` and allow only local Vite/React origins (`127.0.0.1:5173`, `localhost:5173`, configurable via CLI flags).
2. **Snippet context window.** Include up to `300` characters before and after `passage.start`/`end` from the same page or abstract in `PassageDetail`.

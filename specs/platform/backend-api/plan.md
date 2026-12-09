# Backend API — implementation plan

**Status:** Proposed for team review. Implementation has not started.

## Delivery boundary

Keep HTTP routing thin inside [src/research_gap/jobs/api.py](../../../src/research_gap/jobs/api.py) and isolate SQLite read-model assembly into a dedicated `reporting.py` module. Preserve every route, payload shape, and status code already tested in Milestones 2 and 3 while adding dashboard, passage-trace, study-detail, and runtime-config routes cleanly. Offline tests use FastAPI `TestClient` against temporary SQLite databases populated by Engines 1–5 fixtures.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| FastAPI & Uvicorn | Local HTTP routing, Pydantic request/response validation, CORS middleware, and OpenAPI schema generation. |
| Pydantic | Validate `DashboardReport`, `PassageDetail`, `StudyDetail`, and `RuntimeConfigView`. |
| Python standard library | `sqlite3` read-only queries, bounded snippet slicing, and `os.environ` presence-only checks for runtime config. |
| `unittest` | Run `TestClient` integration tests for compatibility, session scoping, passage resolution, partial reports, and secret redaction. |

```text
src/research_gap/jobs/
  contracts.py                         extend SubmitResearch (optional mode), add DashboardReport, PassageDetail, StudyDetail, RuntimeConfigView
  reporting.py                         session-scoped SQLite read assembler joining Engines 1-5 tables
  api.py                               add CORS middleware and /report, /passages/{id}, /studies/{id}, /meta/config routes
tests/
  test_reporting_api.py                TestClient tests for reports, passages, studies, cross-session 404s, CORS, and secret redaction
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `RuntimeConfigView` | `model_identity`, `is_local_model`, `embedding_model`, `providers`, `limits`, and `has_provider_keys: dict[str, bool]` (booleans only, never key strings). |
| `CoverageSummary` | `overall_status`, `provider_coverage`, `attempted_studies`, `analyzed_studies`, `abstract_only_studies`, `metadata_only_studies`, `failed_studies`, and `limitations: tuple[str, ...]`. |
| `DashboardReport` | `job: JobView`, `search_date`, `final_corpus_id`, `disclosure: InferenceDisclosure`, `coverage: CoverageSummary`, `studies`, `matrix`, `graph`, `candidates`, `revisions`, `decisions`, and `usage`. Downstream stage fields remain `None` until committed. |
| `PassageDetail` | `session_id`, `study_id`, `title`, `version: PaperVersion`, `document_id`, `availability`, `parsing`, `passage: Passage`, `context_before`, and `context_after`. |
| `StudyDetail` | `session_id`, `study: Study`, `versions: tuple[PaperVersion, ...]`, `documents: tuple[SourceDocument, ...]` (without full PDF binary), `profile: PaperProfile | None`, and `acquisition_notes`. |

## Execution and persistence

1. **Maintain backward-compatible intake.** Keep `POST /research/jobs` accepting existing `{"idea", "date_from", "date_to", "language"}` payloads while allowing optional `mode` (`"fixture" | "discovery" | "full"`). Persist `mode` in `sessions` or `workflow_runs`.
2. **Assemble reports transactionally in read-only mode.** In `reporting.py`, open one read snapshot (`JobRepository.connect()`) scoped strictly by `WHERE session_id = ?` so `DashboardReport` reflects a consistent point-in-time state across `workflow_runs`, `discovery_runs`, `source_documents`, `paper_profiles`, `comparison_snapshots`, `gap_candidates`, `revisions`, and `decisions`.
3. **Resolve passage citations accurately.** Look up `passages` joined through `source_documents` (`WHERE s.session_id = ? AND p.id = ?`). Slice `context_before` (`max(0, start - 300) : start`) and `context_after` (`end : end + 300`) from `document.pages[page - 1]` (or `document.abstract`), guaranteeing exact match with stored text.
4. **Configure safe localhost CORS.** Add `CORSMiddleware` configured exclusively with explicit local development origins (`http://127.0.0.1:5173`, `http://localhost:5173`, or CLI `--cors-origin`), `allow_methods=["GET", "POST"]`, and `allow_credentials=False`.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Mismatched or missing IDs on any route | Return `404` (`"Research artifact not found"`) regardless of whether the ID exists in another session. |
| Job still running when `/report` is polled | Return `200` with committed stage data so far, `partial_stage_notice`, and `None` for unstarted stages. |
| Corrupt stored JSON or unexpected SQLite error | Return `500` generic safe JSON error without stack traces, file paths, or raw user/paper text. |
| Clarification answered in non-clarification state | Return `409` (`"Research job is not awaiting clarification"`). |

Never expose environment variables, API keys, or raw database connection errors in HTTP payloads.

## Testing and verification

Test all routes through FastAPI `TestClient` against seeded multi-session SQLite databases covering completed runs, mid-run partial reports, cross-session `404` probes, exact `PassageDetail` offsets, CORS preflight headers, and key-redaction verification.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -p "test_*api*.py" -v
```

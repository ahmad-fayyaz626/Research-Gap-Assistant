# Backend API — implementation tasks

**Status:** Proposed. Implementation has not started.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| BA-T01 · Read-model contracts & `/meta/config` | Workflow Orchestration (`WO-T01`) | Add `RuntimeConfigView`, `CoverageSummary`, `DashboardReport`, `PassageDetail`, and `StudyDetail` to `jobs/contracts.py`; implement `GET /research/meta/config` confirming zero leaked API keys. | `test_reporting_api.py` |
| BA-T02 · Session-scoped reporting assembler | Engines 1–5 SQLite tables | Implement `jobs/reporting.py` joining all engine outputs in one consistent SQLite read snapshot strictly scoped by `session_id`. | `test_reporting_api.py` |
| BA-T03 · Report & study endpoints | BA-T01, BA-T02 | Wire `GET /research/sessions/{session_id}/jobs/{job_id}/report` and `GET /research/sessions/{session_id}/studies/{study_id}`; test partial mid-run projections and cross-session `404` isolation. | `test_reporting_api.py` |
| BA-T04 · Passage citation trace endpoint | BA-T02 | Wire `GET /research/sessions/{session_id}/passages/{passage_id}`; verify exact `PaperVersion`, `page`/`None`, offsets, verbatim quote, and context window slicing. | `test_reporting_api.py` |
| BA-T05 · Localhost CORS, error hygiene & compatibility | BA-T01–T04 | Configure restricted localhost CORS, verify safe `500`/`404` responses, and run full Milestone 2/3 compatibility tests alongside new API tests. | `test_job_lifecycle.py`, `test_reporting_api.py` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| BA-01, BA-07 · Backward compatibility & non-blocking SQLite routes | BA-T01, BA-T05 |
| BA-02, BA-06 · Session isolation, localhost CORS & secret safety | BA-T01, BA-T03, BA-T05 |
| BA-03, BA-04, BA-05 · Complete/partial dashboard reports & passage trace | BA-T02, BA-T03, BA-T04 |

Close Backend API work after `TestClient` tests, OpenAPI parity review with the Frontend owner, and existing regression checks pass and are recorded in [verification.md](verification.md).

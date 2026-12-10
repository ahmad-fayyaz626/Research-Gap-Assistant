# Document Processing — implementation tasks

**Status:** Initial shortlist acquisition implemented. See [verification](verification.md) for results and limitations.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| DP-T01 · Contracts and additive SQLite schema | Milestones 1–3 | Use `RankedStudy` as the input, and store acquired `PaperVersion` and `SourceDocument` records together. Add `study_attempts`, `source_documents`, `acquisition_attempts`, and `corpus_snapshots`. Verify fresh and Milestone 3 databases. | `test_acquisition.py` |
| DP-T02 · SSRF-safe URL & redirect validator | DP-T01 | Implement scheme validation, DNS resolution, `ipaddress` private/loopback/link-local/reserved rejection, and per-hop manual redirect validation without making external requests. | `test_fetcher.py` |
| DP-T03 · Bounded streaming downloader & atomic store | DP-T02 | Stream open-access files with timeout and `25 MB` byte cap via `httpx`, validate magic/content headers, redact URL credentials, and write atomically (`os.replace`) into `<storage_root>/<session_id>/<document_id>/`. | `test_fetcher.py` |
| DP-T04 · Deterministic PDF page parser | DP-T01 | Use PyMuPDF to preserve `1`-based page text, ordered text blocks, bounding boxes, and offset ranges. Verify two-column layouts and detect corrupt, encrypted, scanned, or detectably incomplete extraction while preserving exact-version abstracts. | `test_parser.py` |
| DP-T05 · Version selection & `45`-study cap guard | DP-T01 | Resolve `scored_version_id` vs open-access sibling `acquired_version_id`, count unique `study_id`s once per job in `study_attempts`, and stop cleanly at `45` unique attempted studies. | `test_repository.py`, `test_service.py` |
| DP-T06 · Retry, partial failure & crash replay | DP-T03–T05 | Wire `AcquisitionService` with SQLite attempt reservations; verify transient `429`/timeout recovery, permanent `403`/`404` non-retry, sibling isolation, and restart after partial batch without re-downloading or double-counting. | `test_service.py` |
| DP-T07 · Milestone 4 handoff fixture | DP-T06 | Build an Engine 1 shortlist fixture (open-access PDF, failed PDF with abstract, abstract-only, metadata-only, preprint pair, version drift) and verify output passes directly into `rag/` and `understanding/`. | `test_service.py` |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| DP-01, DP-04 · Unique study slots, 45-cap, and version provenance | DP-T01, DP-T05 |
| DP-02, DP-03, DP-07 · Legal access, SSRF safety, bounded retries | DP-T02, DP-T03, DP-T06 |
| DP-05, DP-06 · Availability vs parsing split and deterministic pages | DP-T04, DP-T07 |
| DP-08 · Write-ahead reservations and restart replay | DP-T01, DP-T06 |

Close Milestone 4a after offline tests, schema-migration checks, and the Milestone 4b RAG integration fixture pass and are recorded in [verification.md](verification.md).

# Document Processing — implementation plan

**Status:** Implemented (initial shortlist acquisition and the adaptive amendment). This is the original plan; for the code as built and its limits see [tasks.md](tasks.md), [verification.md](verification.md) and the [adaptive processing plan](adaptive-processing-plan.md).

## Delivery boundary

Document processing connects [Engine 1's shortlist](../../001-research-discovery/spec.md) (and [Engine 5's](../../005-evidence-verification/spec.md) newly discovered studies) to local storage, SQLite, and [Passage Indexing and Retrieval](../rag/spec.md). Keep existing fixture and discovery worker modes intact while adding acquisition as an independent package under `src/research_gap/acquisition/`. Offline tests substitute `httpx.MockTransport` and tiny synthetic PDF payloads without hitting live paper repositories.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | `ipaddress` and `socket.getaddrinfo` SSRF guards, `hashlib.sha256`, `os.replace` atomic file writes, `sqlite3` transactions, and test clocks. |
| Pydantic | Validate `AcquisitionConfig`, `AcquisitionOutcome`, `CorpusSnapshot`, `PaperVersion`, and `SourceDocument` invariants at boundaries. |
| HTTPX | Stream open-access downloads with `follow_redirects=False`, per-hop validation, independent timeouts, and deterministic `MockTransport` tests. CORE's public `core.ac.uk/download/<id>.pdf` links refuse automated clients (HTTP 403), so with `CORE_API_KEY` set they are read from `https://api.core.ac.uk/v3/outputs/<id>/download` (approved 2026-12-11). The key is sent only to that HTTPS host, never to a redirect target, never logged. |
| PyMuPDF | Extract deterministic page text and block geometry. Use page layout to reconstruct two-column reading order and retain block offsets into the stored text. |
| `unittest` | Run offline unit, SSRF/parser edge-case, SQLite migration, and crash-replay tests. |

```text
pyproject.toml                         declare PyMuPDF in the acquisition extra
src/research_gap/
  acquisition/
    __init__.py
    contracts.py                       config, target, outcome, and batch handoff contracts
    fetcher.py                         SSRF-safe URL/redirect validation, bounded download, local store
    parser.py                          deterministic 1-based PDF page extraction and abstract fallback
    repository.py                      SQLite tables for studies, versions, attempts, documents, snapshots
    service.py                         batch acquisition orchestrator enforcing the 45-study cap
tests/acquisition/
  fixtures/                            synthetic valid/corrupt/scanned/encrypted PDF bytes
  test_contracts.py                    source/parsing validation and version provenance invariants
  test_fetcher.py                      SSRF IP blocking, redirect checks, size/timeout caps, atomic writes
  test_parser.py                       1-based page mapping, normalization, corrupt/empty PDF handling
  test_repository.py                   schema migration (fresh + Milestone 3 DB), cap enforcement, replay
  test_service.py                      mixed shortlist batch, retries, version drift, crash recovery
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `AcquisitionConfig` | `storage_root`, `max_bytes` (`<= 25_000_000`), `timeout_seconds`, `max_redirects`, `retries`, `per_host_interval`, and `allowed_content_types`. Reject invalid bounds before network dispatch. |
| `AcquisitionTarget` | `session_id`, `job_id`, `study_id`, `scored_version_id`, `title`, and `versions: tuple[Record, ...]` ordered by preference. |
| `AcquisitionOutcome` | `session_id`, `job_id`, `study_id`, `scored_version_id`, `acquired_version_id`, `paper_version: PaperVersion`, `document: SourceDocument`, `status`, `failure_reason`, `sha256`, and sanitized `source_url` (no query secrets). |
| `AcquisitionBatchResult` | `session_id`, `job_id`, `corpus_id`, `outcomes: tuple[AcquisitionOutcome, ...]`, `attempted_studies`, `full_text_parsed`, `full_text_failed_with_abstract`, `abstract_only`, `metadata_only`, `failed_fetches`, and `cap_reached`. |

## Execution and persistence

1. **Verify cap and replay state.** Query `study_attempts` in SQLite for `job_id`. If `(job_id, study_id)` already has a committed `SourceDocument` in this run, return the committed `AcquisitionOutcome` immediately without downloading or counting another slot. If `count(study_attempts) >= 45`, stop admitting new studies and mark `cap_reached=True`.
2. **Reserve study slot before dispatch.** Insert `(job_id, study_id, started_at)` into `study_attempts` inside a SQLite `BEGIN IMMEDIATE` transaction before selecting URLs or issuing HTTP calls. This ensures crashed attempts count transparently toward the `45`-study cap until resolved or safely re-evaluated.
3. **Validate URLs and download safely.** Select candidate PDF/text URLs from `target.versions` (preferring `scored_version_id` first, then open-access siblings). Validate scheme (`http`/`https`), resolve DNS via `socket.getaddrinfo`, verify all resolved IPs are globally routable via `ipaddress.is_global`, and stream with `follow_redirects=False` (re-validating every redirect target up to `max_redirects`). Enforce `max_bytes` during chunk streaming and write to `.tmp` before `os.replace` to `<storage_root>/<session_id>/<document_id>/source.pdf`.
4. **Parse deterministically or fall back cleanly.** Run PyMuPDF in a separate process under the remaining acquisition deadline and per-operation timeout. Bound accepted page count and extracted characters. Record ordered block offsets against the canonical page string. Reject detected repair, encryption, corrupt text, missing text, or ambiguous reading order with a safe reason and preserve the exact version's abstract. Keep physical PDF page numbers one-based regardless of printed page labels.
5. **Commit document and corpus snapshot atomically.** In one SQLite transaction, upsert `studies`, `paper_versions`, `source_documents`, settle `acquisition_attempts`, and write/update the immutable `CorpusSnapshot` (`corpus_snapshots` + `corpus_documents`) for `session_id`.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Non-HTTP scheme, private/loopback IP, or unsafe redirect | Reject immediately (`ssrf_blocked_url`), zero retries, zero local file writes; fall back to exact-version abstract or `metadata_only`. |
| `401`, `403`, `404`, `410`, or paywall HTML (`text/html`) | Record permanent access status (`access_denied_<code>` or `non_pdf_content_type`) without retrying; keep sibling versions/abstract fallback. |
| `429`, `408`, `5xx`, or stream timeout | Respect `Retry-After` within remaining time and `retries` limit; retain unresolved attempt visibility in `acquisition_attempts` if interrupted. |
| Corrupt, encrypted, or scanned image PDF | Mark `parsing="failed"` with diagnostic reason; preserve usable `abstract` on `SourceDocument` and continue remaining studies. |
| Global `45`-study cap reached | Halt admission of new studies cleanly with `cap_reached=True`; commit outcomes for all admitted studies. |

Strip credentials/query tokens from logged or persisted URLs, keep PDF contents out of routine logs, and surface only sanitized failure reasons to the job view.

## Testing and verification

Use deterministic synthetic PDF files and `httpx.MockTransport` covering valid multi-page PDFs, corrupt headers, encrypted PDFs, image-only PDFs, SSRF redirect chains, `429` retry recovery, version drift between `scored_version_id` and `acquired_version_id`, and `45`-study cap cutoff. Test SQLite schema initialization against both a fresh database and a copy of a Milestone 3 database.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/acquisition -v
```

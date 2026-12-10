# 002a — Document Processing

**Status:** Adaptive architecture approved and implemented for new runs. See the [architecture amendment](architecture-amendment.md) and [verification](verification.md) for operating limits and acceptance results.

## Start here

Document processing sits between [Engine 1](../../001-research-discovery/spec.md) (or [Engine 5](../../005-evidence-verification/spec.md)) and local passage indexing. It takes a ranked study shortlist, checks legal open access, downloads permitted source files safely, extracts `1`-based page text while preserving abstracts, and hands durable `SourceDocument` records to [Passage Indexing and Retrieval](../rag/spec.md). It does not chunk text, compute embeddings, or extract research claims.

1. [Engine 1](../../001-research-discovery/spec.md) produces `DiscoveryResult.selected` with study IDs, scored versions, and candidate access locations.
2. Milestone 4a acquires and parses those sources (and re-runs cleanly when [Engine 5](../../005-evidence-verification/spec.md) feeds newly discovered studies). Start with the [task list](tasks.md) once Milestone 3 and shared contracts are ready, and use the [plan](plan.md) for boundary details.
3. [Milestone 4b (RAG)](../rag/spec.md) chunks and indexes the resulting `SourceDocument` records for [Engine 2](../spec.md).

**Outcome.** Given ranked or critic-discovered studies, produce session-scoped `PaperVersion`, `SourceDocument`, `CorpusSnapshot`, and unique study-attempt records with clear access and parsing outcomes. A teammate or downstream engine can tell which exact version was acquired, whether full text or only an abstract was usable, why any download or parse failed, and how many unique study slots remain in the run's `45`-study cap.

## Scope and boundaries

This package delivers Milestone 4 acquisition and parsing in the [roadmap](../../../ROADMAP.md). Follow [ARCHITECTURE.md](../../../ARCHITECTURE.md) for session isolation, preprint/published single-slot accounting, untrusted-input bounds, and replay-safe SQLite writes.

| Boundary | Responsibility |
| --- | --- |
| Job runner / Critic → acquisition | Supply `session_id`, `job_id`, unique `study_id`, candidate `Record` versions (`scored_version_id` and `locations`), and remaining global capacity under the `45`-study cap. |
| URL & access gate | Filter candidate locations for legally accessible content, validate URL schemes and resolved IPs against SSRF rules, inspect redirects hop-by-hop, and enforce byte and timeout ceilings. |
| Acquisition → local store & SQLite | Atomically persist permitted files (`source.pdf`, extracted `pages.json`), `PaperVersion`, `SourceDocument`, `study_attempts`, and `CorpusSnapshot` rows scoped to `session_id`. |
| PDF / text parser | Preserve `1`-based physical pages, accepted region text, source coordinates, and extraction gaps. Isolate page and region failures and preserve the exact-version abstract. |
| Acquisition → RAG & Engine 2 | Publish `AcquisitionBatchResult` with `acquired_version_id`, `scored_version_id`, `availability`, `parsing`, failure reasons, and updated `attempted_studies` and `CorpusSnapshot` IDs. |

## Inputs and outputs

**Inputs.** `session_id`, `job_id`, ordered target studies (`RankedStudy` from Engine 1 or deduplicated `Record` groups from Engine 5), current `CorpusSnapshot` ID (if extending an existing corpus), global ceiling (`45` unique attempted studies total across initial and critic work), and configured download/parse bounds (max bytes, timeouts, redirect limit, retry budget, local storage root).

**Outputs.** Persist and return session-scoped acquisition artifacts containing:

- Canonical `Study` and `PaperVersion` records linking `study_id`, `version_id`, `kind`, `peer_reviewed`, and provider references, explicitly recording both `scored_version_id` and `acquired_version_id` whenever acquisition resolves to a different version than ranking scored.
- `SourceDocument` records enforcing [contracts.py](../../../src/research_gap/contracts.py) invariants: `availability` (`full_text`, `abstract_only`, `metadata_only`) stored independently from `parsing` (`parsed`, `failed`, `not_attempted`), with `1`-based `pages` when parsed and exact-version `abstract` preserved when available.
- Local atomic file artifacts under `<storage_root>/<session_id>/<document_id>/` plus content SHA-256 hashes, fetched URL provenance (credentials stripped), and explicit failure reasons.
- Updated `CorpusSnapshot` (`starting` for initial batch, incremented `CorpusSnapshot` when critic rounds add documents) and exact run counters for `attempted_studies`, `full_text_parsed`, `full_text_failed_with_abstract`, `abstract_only`, `metadata_only`, and failed fetches.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| DP-01 | Validate session/job ownership and check remaining global unique-study capacity before any external fetch. Count a unique `study_id` as **attempted** once when acquisition starts for that study in the job, regardless of whether downloading or parsing succeeds. Reject attempts beyond `45` unique studies cleanly without dispatching network requests. |
| DP-02 | Acquire only legally accessible open-access full texts (e.g., arXiv PDFs, open-access repositories, provider-supplied open PDF links) or provider-supplied abstracts. Never scrape behind authentication walls, bypass paywalls, or store credentials in stored URLs, artifacts, or logs. |
| DP-03 | Treat every candidate URL, HTTP redirect, response header, and PDF file as untrusted data. Enforce `http`/`https` schemes only, resolve hostnames prior to connection, reject loopback, private, link-local, multicast, and reserved IPs (re-checking on every manual redirect hop within a strict max-hop bound), stream-check content size (`<= 25 MB`), verify MIME/magic bytes (`%PDF-` or `text/plain`), and enforce request timeouts. |
| DP-04 | Resolve candidate versions deterministically when multiple versions exist for one `study_id`. Prefer an open-access full-text version when available; if the acquired version differs from Engine 1's `scored_version_id`, record both IDs explicitly so downstream extraction and UI cite the actual text examined. Acquiring a second version of an already-attempted `study_id` consumes zero extra study slots. |
| DP-05 | Keep `availability` strictly independent from `parsing` per `SourceDocument`. A downloaded corrupt, encrypted, or image-only PDF is `full_text` with `parsing="failed"`; preserve the exact-version abstract when present. If no PDF is downloaded, record `abstract_only` or `metadata_only` with `parsing="not_attempted"`, and record any failed fetch separately. |
| DP-06 | Use PyMuPDF to extract native lines. Accept independently ordered regions and quarantine invalid lines, overlaps, or unresolved layout. Use the installed PyMuPDF4LLM conditionally to propose ordering. Admit fallback output only through verified native source alignment and deduplicate overlapping regions. Persist exact region offsets, geometry, parser revisions, and coverage without renumbering pages. |
| DP-07 | Bound retries for transient HTTP errors (`429`, `408`, `5xx`, transport timeouts) within remaining job time and per-host rate spacing. Stop immediately without retrying on permanent errors (`401`, `403`, `404`, `410`, SSRF blocks, unsupported media types, oversized files, corrupt PDFs). Failure on one study never aborts healthy siblings. |
| DP-08 | Record external download attempts in SQLite before network dispatch and commit local files atomically (`tmp` + rename) before committing `SourceDocument` and `CorpusSnapshot` rows. On worker restart, reuse committed documents and study-attempt records without re-downloading or duplicating `attempted_studies`. |

## Acceptance criteria

Exercise these cases using a mocked HTTP transport, synthetic PDF byte fixtures, a fake clock, and a temporary SQLite database. Live open-access fetch checks run separately.

| Case | Observable result |
| --- | --- |
| Access & parsing separation (`DP-05`, `DP-06`) | An open-access PDF produces `availability="full_text"`, `parsing="parsed"`, non-empty `pages`, and locally stored text. A corrupt or image-only PDF with an abstract yields `availability="full_text"`, `parsing="failed"`, `pages=()`, and preserves `abstract`. A `403` without an abstract yields `metadata_only` and `not_attempted`. |
| SSRF & payload safety (`DP-03`, `DP-07`) | `file://` URLs, `127.0.0.1` / `169.254.169.254` hosts, redirects from public URLs to private IPs, oversized streams (`> 25 MB`), and non-PDF payloads disguised as PDFs are rejected with zero retries and zero partial local files. |
| Preprint pair & version drift (`DP-01`, `DP-04`) | A ranked study with both a publisher `scored_version_id` and an open-access arXiv version consumes `1` attempted-study slot and records both `scored_version_id` and `acquired_version_id` accurately. |
| Global 45-study cap (`DP-01`) | Given `44` already-attempted studies in a job and `3` new candidates, only the `45`th study is attempted; candidates `46` and `47` are stopped before network dispatch with an explicit cap reason. |
| Resilience & replay (`DP-07`, `DP-08`) | Transient `429` followed by `200` recovers within retry budget; `404` does not retry while siblings finish. Killing the worker after committing `2` of `4` studies and resuming reuses the `2` stored files, finishes the remaining `2`, and reports `4` attempted studies total. |

## Proposed defaults

1. **Transfer bounds.** Max PDF size `25 MB`, per-request timeout `20s`, max `3` manual redirects, `1` transient retry per candidate URL.
2. **Study-slot cap.** Enforce the global ceiling of `45` unique attempted studies per run across initial acquisition and critic rounds.
3. **Fallback priority.** Try legally accessible full text on the scored version first, then an open-access sibling version of the same `study_id`, falling back to exact-version abstract before `metadata_only`.

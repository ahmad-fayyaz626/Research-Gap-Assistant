# P3 — Frontend (Research Dashboard)

**Status** Local dashboard implemented. See [launch guide](../../../frontend/README.md). Fresh hosted validation remains pending.

## Decision-first amendment (approved 2026-12-12)

The first view after a run shows the verdict, its tier and the quoted counterexample or gap candidates. An abstract-tier verdict carries a visible "abstract evidence, not verified in full text" label. The literature gaps (up to 5) come next, each with its research question, attribution, qualitative strength and scope notes. The matrix, graph and study list follow below. While the job runs, progress shows the fast-path stages (`screen`, `acquire`, `index`, `compare`, `decide`, `gaps`).

## Start here

The Frontend is the local React + TypeScript dashboard in [frontend/](../../../frontend/src/). It submits a researcher's idea and constraints to the [Backend API](../backend-api/spec.md), shows pre-run model data-flow disclosures, polls job progress, handles clarification prompts, and renders the full research workspace: ranked studies, access/parsing coverage, comparison matrix, NetworkX evidence graph, candidate gaps, revision timelines, critic decisions, and click-through citation drawers. It never computes scores, runs searches, or mutates engine decisions in the browser.

1. [Backend API](../backend-api/spec.md) serves session-scoped JSON endpoints from `127.0.0.1:8000`.
2. Milestone 8 builds the React + TypeScript client in `frontend/src/`. Start with the [task list](tasks.md) once Backend API read endpoints are ready, and follow the [plan](plan.md) for routes, hooks, and safe rendering rules.
3. [Milestone 9](../evaluation/spec.md) uses this dashboard alongside frozen evaluation exports for the final course demo and deliverables.

**Outcome.** Complete a local analysis run from the browser, inspect partial runs and coverage gaps honestly, and trace any gap candidate or critic decision all the way back through its revision history to the exact cited `PaperVersion` and verbatim passage text.

## Scope and boundaries

This feature delivers Milestone 8 in the [roadmap](../../../ROADMAP.md). Follow [ARCHITECTURE.md](../../../ARCHITECTURE.md) for qualitative reporting, partial-coverage transparency, model data-flow visibility, and safe rendering of untrusted external text.

| Boundary | Responsibility |
| --- | --- |
| Researcher → Intake View | Enter research idea, optional `date_from`/`date_to` and `language`, inspect `/meta/config` data-flow disclosure before submitting, and submit via `POST /research/jobs`. |
| Polling Hook → Backend API | Poll `GET /jobs/{job_id}` while active, prompt inline on `awaiting_clarification`, and load `DashboardReport` and `PassageDetail` cleanly under `(session_id, job_id)`. |
| Dashboard Views | Present coverage & studies, comparison matrix, interactive graph, candidate gaps & revisions, critic decisions (`retain`, `refine`, `reject`, `uncertain`), source passage drawer, and usage/search date footer. |
| Browser Security Boundary | Escape all paper titles, abstracts, quotes, and provider URLs safely; allow `http:`/`https:` links only and store zero credentials or secrets in browser state. |

## Inputs and outputs

**Inputs.** User form inputs (`idea`, optional `date_from`, `date_to`, `language`, optional clarification answer) and typed JSON responses from [Backend API](../backend-api/spec.md) (`RuntimeConfigView`, `JobView`, `DashboardReport`, `StudyDetail`, `PassageDetail`).

**Outputs.** Local HTTP requests to the FastAPI backend and interactive, escaped HTML views in the browser allowing end-to-end inspection of papers, coverage, matrix cells, graph edges, candidate revisions, decisions, citations, and resource consumption.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| FE-01 | Validate non-empty idea text and `date_from <= date_to` client-side before submission. Fetch `GET /research/meta/config` and visibly display whether inference uses a local model or hosted service, which providers receive search queries, and confirm local on-device embeddings prior to job start. |
| FE-02 | Track `(session_id, job_id)` in URL state so page reloads recover the active run. Poll `JobView` while `queued` or `running`, display active stage and live study/call counts, and switch seamlessly to an inline clarification prompt when `status == "awaiting_clarification"`, resuming polling after submission. |
| FE-03 | Display run date (`search_date`), `final_corpus_id`, completion status (`complete` vs `partial` vs `failed`), per-provider search coverage (`complete`, `partial`, `failed`, `unattempted`), and distinct counts for `attempted_studies`, `analyzed_studies`, `abstract_only_studies`, `metadata_only_studies`, and `failed_studies`. Partial runs must display a clear banner rather than appearing complete. |
| FE-04 | Render the comparison matrix showing one row per unique `study_id` (noting merged preprint/published versions), normalized labels alongside verbatim `original_values`, and distinct visual badges for `unreported`, `insufficient_evidence`, and `unavailable` cells. Render the evidence graph interactively so selecting any factual edge inspects its `study_id`, `version_id`, and backing passage citations. |
| FE-05 | Render up to `5` candidate gaps showing `claim`, `rationale`, research `question`, `author_reported` vs `analyst_inference` tags, qualitative strength (no invented numerical novelty percentages), full revision history (`rev-1 -> rev-2`), and critic `Decision` outcomes (`retain`, `refine`, `reject`, `uncertain`) with supporting and conflicting passage lists separated side-by-side. |
| FE-06 | Support click-through citation tracing from any matrix cell, graph edge, gap rationale, or supporting/conflicting decision passage: query `GET /passages/{passage_id}` and open a `PassageDrawer` displaying `study_id`, exact `PaperVersion` (`kind`, `peer_reviewed`, provider work ID), `document_id`, `availability`/`parsing`, `page` (or `Abstract`), character offsets, and highlighted verbatim quote inside its context snippet. |
| FE-07 | Display run-wide resource consumption (`provider_calls`, `model_calls`, `model_tokens`, `elapsed_seconds`, `estimated_cost`) and `InferenceDisclosure` clearly, distinguishing live discovery runs from frozen benchmark evaluations when labelled. |
| FE-08 | Treat all study titles, abstracts, passage quotes, and URLs as untrusted external content. Use React's built-in text escaping exclusively (no `dangerouslySetInnerHTML`, `innerHTML`, or `eval`), validate external `record.locations` links strictly against `http:`/`https:` schemes with `rel="noopener noreferrer"`, and render malformed/unsafe URLs as inert text. |

## Acceptance criteria

Exercise these cases using component/integration tests against mocked API responses plus a full local browser run against FastAPI + worker.

| Case | Observable result |
| --- | --- |
| Intake, disclosure & reload (`FE-01`, `FE-02`) | Pre-submit banner displays configured model/provider disclosure; invalid date ranges block submission before network calls; submitting shows live polling and survives browser reload via `(session_id, job_id)` URL params. |
| Clarification round-trip (`FE-02`) | Receiving `status="awaiting_clarification"` renders the question inline; submitting the answer posts to `/clarification` and resumes polling until `completed`. |
| Partial coverage honesty (`FE-03`) | A run with `CORE: failed` and `1` failed PDF displays a visible partial-coverage notice and separates `attempted_studies` from `analyzed_studies`, `abstract_only_studies`, and `failed_studies`. |
| End-to-end demo citation trace (`FE-04`, `FE-05`, `FE-06`) | Clicking a candidate gap (`gap-v1`) -> inspecting its `reject` verdict on `expanded-v2` -> clicking the conflicting passage (`known-counterexample`) opens `PassageDrawer` showing `followup-v1`, `page 1`, offsets `0..87`, and verbatim quote. |
| Untrusted input & XSS guard (`FE-08`) | Seeded paper titles/quotes containing `<script>alert(1)</script>`, `<img onerror=...>`, and `javascript:alert(1)` external links render harmlessly as plain text with zero script execution or clickable `javascript:` anchors. |

## Proposed defaults

1. **Polling cadence.** Poll `JobView` every `1.5s` while `queued`/`running`, stop during `awaiting_clarification` or terminal states (`completed`/`failed`), and load `/report` once on stage advances or terminal completion.
2. **Qualitative presentation.** Display critic outcomes (`Retain`, `Refine`, `Reject`, `Uncertain`) and qualitative gap labels without inventing synthetic numerical novelty scores.
3. **Visual hierarchy.** Keep coverage warnings and `author_reported` vs `analyst_inference` labels prominent above detailed tables.
The local presentation build also supports read-only M3 and M4 demonstration folders, with live results kept separate.

## Live research map

Show committed searches, then selected studies, then the most recent saved comparison. Only a saved comparison edge can represent a research claim. Identify evidence tier, polarity and version. A selection or query does not establish support. Empty and interrupted stages must never show fabricated data.

## Actionable verification
Distinguish initial idea support from independent literature decisions. Use readable cited evidence where relevant, preserve conflicting results and unknowns. Pending, interrupted and completed jobs must be distinguishable.

## End-to-end reliability
Concurrent screening must respect prior dispatches without treating fresh reservations as legacy attempts. Large idea assessments must preserve evidence identity and counterevidence. Unusable verification plans must not silently prevent a bounded counter search. Explain missing coverage and preserve uncertainty.

Show studies selected by each candidate's verification queries, including relevant abstracts that challenge broad novelty. A query hit alone never qualifies as a verified finding.

Explain inconsistent judgments on identical evidence even if the saved explanation is incomplete. Attribute the original signal separately from subsequent refinements.

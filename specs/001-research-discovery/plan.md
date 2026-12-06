# SPEC-001 — Implementation Plan

**Status:** Proposed for team review

Read the [feature requirements](spec.md) first. This plan proposes how to build Engine 1 inside the backend. The [task list](tasks.md) breaks the work into reviewable changes, and the [verification guide](verification.md) defines the expected evidence.

## Discovery flow

| Step | What it receives | What it hands off |
| --- | --- | --- |
| 1. Validate intake | The original research idea | A valid request, an actionable rejection, or a clarification request. A rejected or unclear request ends before literature search. |
| 2. Plan the search | The valid request | A structured intent, key concepts, explicit constraints, and candidate queries. Keep the original idea and distinguish user constraints from inferred terms. |
| 3. Retrieve candidates | Validated queries and remaining budget | OpenAlex records and a search log with attempted queries, filters, timestamps, and outcomes. |
| 4. Normalize and deduplicate | Provider records and query references | Distinct papers with stable source IDs, explicit missing fields, and merged query references where identity is confirmed. |
| 5. Rank and report | Eligible papers and search log | A ranked list and run outcome. The output explains if the list is short, if coverage was interrupted, and what downstream document processing can use. |

## Proposed design

- **Engine and contracts.** Keep discovery behind a callable backend engine. Define typed contracts for request, intent and queries, paper metadata, search attempts, and the final result. Agree on the contract with the future document-processing owner before parallel implementation. Use the existing discovery and schema directories.
- **Bounded agent behavior.** An injected LLM proposes structured concepts and queries. The engine validates these before any provider call. For example, it can accept a suggested synonym for a sparse search only if the approved policy allows refinement and explicit constraints stay intact. Application logic controls approved tools, allowed filters, retries, and termination. The model provider remains configurable.
- **OpenAlex boundary.** Keep provider requests and response translation in a dedicated adapter. Record page and query outcomes, preserve records from successful requests if a later request fails, and classify a rejected request, authentication failure, rate limit, timeout, and provider outage separately. When retrying is appropriate, honor any provider delay within the run budget. Consult the official [search](https://help.openalex.org/api/searching/), [pagination](https://help.openalex.org/api/paging/), and [error handling](https://help.openalex.org/api/errors/) documentation during implementation.
- **Paper identity.** Consolidate consistent records by OpenAlex work ID or normalized DOI. Preserve all contributing query references. Keep weak title matches separate and report conflicting identifiers for review.
- **Ranking and outcome.** Apply the approved eligibility policy before ranking. Start with a reproducible relevance baseline using the topic and available bibliographic text, with a stable tie order. Compare against provider order on the same labeled candidate pool before choosing a final ranking approach. Treat result count and coverage as separate concerns so an interrupted run with 20 papers can still report partial coverage.
- **Test boundaries.** Use fixtures for model output, OpenAlex responses, and timing so teammates can run the checks offline. Record configuration and corpus snapshots for ranking evaluation. Keep any live smoke check separate from the repeatable checks.

## Decisions before implementation

Use the decision IDs in [spec.md](spec.md). Approve the input and filter policy, relevance and evaluation thresholds, version deduplication policy, search budgets and fallback behavior, and the shared handoff contract. Record the agreed values there before starting any task that depends on them. Confirm project-wide alignment when the foundation documents are available.

## Scope boundary

SPEC-001 ends at the ranked discovery result. PDF acquisition, document processing, persistent storage, API routes, frontend screens, and overall workflow orchestration belong to later specs.

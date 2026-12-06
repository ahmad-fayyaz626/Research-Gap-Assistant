# Engine 1 — implementation tasks

**Status:** Offline implementation tested. Live verification and team review remain open. Use the [plan](plan.md) for design, the [specification](spec.md) for RD-01 through RD-09, and the [verification record](verification.md) for the actual files, commands, and results. The table below describes the original task breakdown. Related checks were grouped by provider, ranking, and workflow in the delivered suite.

Tasks are listed in dependency order. For runnable tests, follow the [verification commands](verification.md#reproduce).

| Task | Depends on | Deliverable and pass condition | Verification file |
| --- | --- | --- | --- |
| T01 · Request and result contracts | — | Establish the package/test layout and validated request, decision, page, record, and result shapes. Accept targets 20, 25, and 30. Reject empty ideas, invalid ranges, and targets 19 or 31 before any external call. A result can express both partial coverage and a full shortlist. | `test_contracts.py` |
| T02 · Frozen discovery pool | T01 | Package versioned fixture pages from all three sources and team relevance labels. Include more than 30 eligible studies, distractors, duplicate hits, a linked version pair, unrelated near matches, and missing metadata. Check that expected groups/labels resolve to fixture IDs and replaying a query/cursor returns the same page. | `test_fixtures.py` |
| T03 · Session-scoped persistence | T01 | Add SQLite schema and repository operations for discovery artifacts. Use a temporary database to prove that recommitting a page preserves its hit count and next cursor, failure rolls back the page transaction, and two sessions cannot read each other's records. | `test_repository.py` |
| T04 · Budget and attempt ledger | T03 | Integrate reservations for calls, tokens, retries, and time through the job-context interface. Exercise denial before dispatch, settlement once, and an unresolved in-flight attempt across restart with a fake clock. A repeated settlement cannot charge twice. | `test_budget.py` |
| T05 · Planner adapter | T01 | Connect one configured model adapter to the shared structured-output/tool interface. Verify schema validation, malformed output, and redacted failures using a stubbed transport. The model can propose a search but only the controller dispatches it. | `test_model_adapter.py` |
| T06 · Intent, query, and fallback policies | T02, T05 | Generate distinct facet-linked queries, keep hard filters separate from inferred terms, and issue one question for material ambiguity. A sparse observation triggers a revised query. Exhausted model retries produce a labelled deterministic fallback with original constraints. | `test_planner.py` |
| T07 · OpenAlex request and pagination | T01, T02 | Implement works search behind the provider interface. Verify captured terms, filters, bounded page iteration, source IDs, empty responses, and repeated cursor detection with mocked HTTP. An unconstrained request sends no date filter. | `test_openalex_pages.py` |
| T07b · Semantic Scholar adapter | T01, T02 | Map search, pagination, filters, bibliographic metadata, and external IDs to the common contract. Replay a multi-page response and a record missing an abstract. | `test_semantic_scholar_pages.py` |
| T07c · arXiv adapter | T01, T02 | Parse search pages, preprint IDs and versions, available DOI links, and feed metadata. Verify pagination, empty feeds, and incomplete records through the same contract. | `test_arxiv_pages.py` |
| T08 · Provider failure policy | T04, T07, T07b, T07c | For each adapter simulate a rate limit followed by success, a delay beyond deadline, transient timeout, credential rejection, and malformed page. Check exact attempt counts, redacted errors, page preservation, and failure versus successful empty search. | `test_provider_failures.py` |
| T09 · Metadata and eligibility | T02, T07, T07b, T07c | Normalize DOI, dates, language, bibliographic fields, abstract text, version links, and access locations. Prove that title-only records remain rankable, unverifiable dates fail an explicit date filter, and a malformed item does not discard valid siblings. | `test_normalize.py` |
| T10 · Study and version identity | T02, T09 | Deduplicate namespaced source IDs, cross-source DOI variants, and verified external identifiers, group recognized versions, and retain all query provenance. Test ambiguous titles, conflicting metadata, and repeat input. Return one study slot for a record present in all three sources, with every source and version inspectable. | `test_identity.py` |
| T11 · Ranking and selection | T09, T10 | Score eligible title/abstract representations with injectable local embeddings. Verify the winning version, tie order, title-only flag, skip reasons, targets, and a seven-study shortfall using fixed vectors over the pooled candidates. Report a missing ranker as a stage failure. | `test_ranking.py` |
| T12 · Local-model quality check | T02, T11 | Run the pinned Sentence Transformers model on the labelled pool. Report Precision@K, selected count, configuration, and comparisons against each source’s own ordering. Assert the directly relevant example outranks the known distractor. | `test_ranking_quality.py` (model) |
| T13 · Adaptive workflow | T04, T06, T08, T11 | Wire LangGraph routes against the test job context. Test clarification and answer, fallback, sparse-result revision, no-progress termination, and partial-page failure. Attempt each provider before additional pages or retries within budget. Rotate single and double outages and verify the pooled shortlist, successful-page retention, and per-source errors. Distinguish total outage from three successful empty searches. | `test_workflow.py` |
| T14 · Restart and acquisition handoff | T03, T13 | Interrupt the stage after a committed page, reopen SQLite, and resume. Reuse committed pages independently per source, including when two sources have the same page token. Compare results with an uninterrupted run. Check ordered IDs, exact versions, progress, usage, unchanged acquisition counters, and isolation under a second session. | `test_recovery.py` |
| T15 · Real worker integration | T14 and roadmap milestone 2 | Submit a discovery job through the local job entry point using frozen dependencies. Observe progress while the worker runs, answer a clarification through the job boundary, and retrieve the durable session result. Verify the handoff without fetching PDFs. | `test_worker_discovery.py` |
| T16 · Three-provider live smoke checks | T07, T08, T09 | Run a separate opt-in bounded search for each provider and record its outcome. Verify a parseable page and query provenance. Exact paper IDs and rank order may vary. | `test_providers_live.py` (live) |

## Acceptance review

| Specification | Tasks supplying evidence |
| --- | --- |
| RD-01, RD-02 · Understanding and adaptive query generation | T01, T05–T06, T13, T15 |
| RD-03, RD-08 · Provider coverage and failure handling | T04, T06–T09, T13, T16 |
| RD-04, RD-05 · Bibliographic integrity and identity | T02, T09–T10 |
| RD-06, RD-07 · Ranking and bounded selection | T10–T14 |
| RD-09 · Progress, accounting, isolation, and replay | T03–T05, T13–T15 |

Close the feature after its frozen workflow and worker acceptance checks pass, recording local-model quality results and the outcome of the separate live check. Keep any unavailable model or provider check visible in the verification record.

# SPEC-001 — Research Discovery Engine

- **Status:** Draft for review
- **Date:** 2026-12-06
- **Architecture component:** Engine 1 — Research Discovery

This specification follows the [Hybrid Architecture](../../Hybrid_Architecture.md) and the agreed feature scope in the request. The [earlier architecture blueprint](../../Research_Gap_Assistant_Agentic_Architecture_v2.pdf) provides context for query planning, provenance, and ranking. The repository inspection did not find Spec Kit configuration, a constitution, `AGENTS.md`, project-wide requirements, a technology-stack document, or shared data models. The contracts below describe feature behavior for review. Project-wide conformance remains to be checked when those documents are available.

Start here for the behavior the team is agreeing to. Read [plan.md](plan.md) for the proposed design, [tasks.md](tasks.md) for implementation order and handoffs, and [verification.md](verification.md) for the checks and review gate.

## Feature overview and objectives

Given a research idea, the engine identifies what the user wants to investigate, derives research concepts and search queries, and returns a deduplicated list of relevant scholarly works from OpenAlex. It targets 20–30 papers when enough relevant works are available within the search limits. The result also shows what was searched and which limits or missing information affected coverage.

The output is the input to document processing. A discovery run establishes which papers were found within its search scope. Claims about research gaps or novelty belong to later stages.

## Scope

**In scope**

- Validate the research idea and identify the topic, central concepts, and explicit constraints.
- Generate topic-aligned search queries, collect OpenAlex results, and record the search scope.
- Normalize metadata, reconcile duplicate records, rank eligible papers by relevance, and report coverage.
- Return usable partial results when available and distinguish them from completed searches with few or zero matches.

**Out of scope**

- PDF acquisition, full-text extraction, paper analysis, embeddings for the downstream RAG index, knowledge graph construction, gap discovery, and evidence verification.
- UI behavior, API endpoints, storage design, provider credentials, and ranking or query-generation algorithms. Implementation choices belong in `plan.md`.
- Additional literature providers and claims of exhaustive coverage or global research novelty.

## User stories

| ID | User story |
| --- | --- |
| RD-US-01 | As a researcher, I want papers relevant to my idea so I can start reviewing the literature. |
| RD-US-02 | As a researcher, I want feedback on unusable input so I can correct it. |
| RD-US-03 | As a reviewer, I want distinct papers and honest metadata. |
| RD-US-04 | As a researcher, I want to know whether a short list reflects sparse results or an interrupted search. |
| RD-US-05 | As a researcher, I want useful feedback when OpenAlex is unavailable or limiting requests. |
| RD-US-06 | As a downstream consumer, I want a stable identity and provenance for each paper so I can locate the source. |

## Functional requirements

| ID | Requirement |
| --- | --- |
| RD-FR-001 | Validate the idea before searching. Reject missing, blank, or malformed input with an actionable reason. Request clarification when the engine cannot establish a usable search intent. |
| RD-FR-002 | Preserve the original idea and derive a concise intent and key concepts. Distinguish explicit user constraints from inferred concepts, synonyms, and scope. |
| RD-FR-003 | Generate one or more relevant search queries traceable to the intent and concepts. Any search refinement or broadening used in a run must preserve explicit constraints and be visible in the search summary. |
| RD-FR-004 | Retrieve candidate records from OpenAlex within the run limits. Record attempted queries, applied filters, outcomes, and the retrieval time for returned records. |
| RD-FR-005 | Normalize paper identity and bibliographic metadata into the output contract. Preserve provider-supplied identifiers and source links. Represent missing values explicitly and never invent bibliographic details, access status, or abstracts. |
| RD-FR-006 | Consolidate records with the same OpenAlex work ID or equivalent normalized DOI when identity evidence is consistent. Preserve the contributing query and record references. Keep ambiguous matches separate and surface materially conflicting identity data. |
| RD-FR-007 | Rank eligible distinct papers by relevance to the original idea and its constraints. Exclude candidates that violate explicit eligibility constraints or fail the agreed relevance policy. Missing optional metadata alone does not make a paper irrelevant. |
| RD-FR-008 | Return a ranked list of 20–30 relevant papers when at least 20 eligible, distinct candidates are available within run limits. Return all eligible papers when fewer than 20 are available, with the reason for the shortfall. |
| RD-FR-009 | Distinguish successful completion, completed search with insufficient results, partial coverage, provider or processing failure, invalid input, and clarification needed. An OpenAlex error, timed-out query, or exhausted limit must be visible and must not be reported as a confirmed absence of papers. |
| RD-FR-010 | Give downstream document processing a stable reference for each returned paper, its source, and any available access metadata. Keep discovery provenance visible at paper and run level. |

## Non-functional requirements

| ID | Requirement |
| --- | --- |
| RD-NFR-001 | Bound elapsed time, query attempts, retries, and candidate volume per run. When a limit interrupts coverage, identify it in the outcome. Numerical limits are pending review. |
| RD-NFR-002 | Respect provider rate-limit signals and any supplied retry delay. Stop within the run budget and distinguish recoverable interruptions from failures that need configuration or input changes. |
| RD-NFR-003 | Treat ideas and retrieved metadata as untrusted data. They must not change permissions, execution limits, or tool destinations. Exclude credentials and secrets from returned error information. |
| RD-NFR-004 | Make ranking and coverage reviewable using ranks, applied constraints, source references, and query outcomes. Under fixed candidates and settings, tied records must have a stable order. |

## Inputs and outputs

These are logical data requirements. Field names, types, and transport representations are deferred to the shared contracts and implementation plan.

| Item | Required information |
| --- | --- |
| Research request | The original research idea as text. Supported constraints must remain distinguishable from inferred scope. Separately supplied filters are pending review. |
| Search intent | Interpreted objective, key concepts, explicit constraints, and any inferred synonyms or scope used for searching. |
| Ranked paper | Stable source identity, provider source reference, rank, contributing query references, and normalized title, authors, venue, publication year, DOI, abstract, and access information where supplied. Missing values remain identifiable. Return only records whose source identity can be traced. |
| Discovery result | Outcome and reason, interpreted intent and ordered papers when available, attempted queries and filters, query outcomes, retrieval timing, and any coverage limitations. Invalid input and clarification responses include a reason and what the user can correct. |

## Dependencies and constraints

- OpenAlex is the required source for discovery. Provider availability, metadata coverage, and rate limits constrain the result.
- Initial domain is AI and computer science. Enforcement for borderline or interdisciplinary topics is pending review.
- Document processing consumes the ranked paper records and available access metadata. Discovery does not require a downloadable PDF.
- The list describes matches found under the recorded queries and limits. A complete run means the planned search finished within scope.

## Open decisions for review

| ID | Decision needed |
| --- | --- |
| RD-OPEN-01 | What input length limits, structured filters, work types, languages, and date constraints must the first release support? How should the engine handle interdisciplinary requests? |
| RD-OPEN-02 | What qualifies a result as relevant enough to return, what Precision@10 threshold is acceptable, and how should evaluation score fewer than ten results? |
| RD-OPEN-03 | Should preprints and published versions with different identifiers count as distinct papers, or should confirmed versions be grouped? What evidence is sufficient to group them? |
| RD-OPEN-04 | What search, candidate, retry, and time limits apply? Must sparse results trigger query expansion, and should valid input have a fallback if intent or query generation fails? |
| RD-OPEN-05 | Can abstract or access metadata be omitted from the downstream handoff when absent, and what canonical identifier and coverage status vocabulary will the shared data models require? |
| RD-OPEN-06 | Where are the approved constitution, agent instructions, requirements, technology stack, and shared data models, and do they add constraints to this specification? |

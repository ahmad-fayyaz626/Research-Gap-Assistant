# Approved architecture

This document is the project baseline. The [Engine 1 specification](specs/001-research-discovery/spec.md) defines the first feature against it. The original diagram and blueprint provide design history.

## Runtime and data ownership

React and TypeScript submit a research idea and constraints to FastAPI. The API persists the session and queued job in SQLite and returns their IDs immediately. The browser polls for stage, progress, coverage, and completion status. One separate local worker from the same codebase executes one analysis at a time. LangGraph coordinates the research workflow inside that worker.

| Component | Responsibility |
| --- | --- |
| SQLite | Authoritative job state, checkpoints, session membership, provider records, document and passage identities, extractions, graph relationships, candidate revisions, decisions, budgets, and usage. |
| Local document storage | Permitted source files and extracted text with version and location mappings. |
| Persistent ChromaDB | Session- and paper-scoped passage retrieval using local Sentence Transformers embeddings. Rebuildable from the stored sources and index configuration. |
| NetworkX | Construct and query the evidence-linked graph from validated records. The same records supply the comparison matrix. |
| Provider adapters | A common discovery interface for OpenAlex, Semantic Scholar, and arXiv. A separate LLM interface supports structured output and tool calling with a configurable local or hosted backend. Implement one model adapter first. |

All research data is associated with a session ID, directly or through an explicit membership record. A job identifies one execution. Keep job execution, storage interfaces, and application logic separate. The first release assumes a local single user and requires no external queue, database server, object store, or authentication service.

## Workflow and engine contracts

| Engine or stage | Input → action → output |
| --- | --- |
| **1. Discovery** | Idea and explicit constraints → planner generates and revises queries within budget → provider adapters return source IDs, queries, dates, metadata, access locations, and search outcomes. The first release searches OpenAlex, Semantic Scholar, and arXiv in each run within one budget. Continue with available providers after a source failure and report coverage per source. Deduplicate the pooled results and rank by relevance to select about 25 unique studies. Use English for initial evaluation and apply only user-specified date constraints. |
| **Document processing** | Selected studies → acquire legally accessible full text, or record abstract/metadata availability → parse text with page and source mapping, chunk it, embed locally, and index it. Record failures and partial access. Keep exact document versions and stable passage references. |
| **2. Research understanding** | Indexed paper → retrieve field-specific passages from that paper → extract problems, methods, datasets, metrics, findings, and limitations. When retrieval is insufficient, broaden the paper-scoped search or inspect relevant sections directly within budget. Return supported fields and explicit unknowns. |
| **3. Research comparison** | Validated profiles → normalize labels while preserving originals → build a comparison matrix and typed graph. Each factual edge links to its source evidence. Count distinct studies when aggregating support. |
| **4. Gap discovery** | Matrix, graph, and retrieved passages → identify recurring limitations, missing evaluations, and comparable conflicting findings → produce up to five scoped candidates with evidence, rationale, and a research question. Label author-reported limitations and analyst inferences. Empty cells alone cannot establish an unresolved problem. |
| **5. Evidence verification** | Candidates → critic searches for both supporting and disconfirming studies → pass new studies through the same acquisition, indexing, and extraction stages. Update the corpus and graph, then reassess existing candidates against new evidence. Store the claim revision, evidence on both sides, decision, and corpus version examined. |
| **Reporting** | Assemble stored results into the dashboard. Show papers, access and analysis coverage, matrix, graph, gaps, research questions, supporting and conflicting passages, revision history, search date, and usage. Label partial runs. Assess evidence qualitatively. Numerical novelty weights and thresholds require experimental calibration. |

The planner, paper analyst, gap reasoner, and critic have distinct decision responsibilities and can share an LLM. Their observations can change the next query, passage request, or claim revision. A deterministic controller checks requested tools, session scope, remaining resources, and allowed transitions. Downloading, parsing, indexing, and accounting are ordinary services.

## Evidence, identity, and coverage

- Keep source availability (full text, abstract only, metadata only) separate from parsing status. A failed PDF parse can coexist with a usable abstract.
- Record explicitly supported facts and explicitly negative statements with their passages. For an unknown field, distinguish information unreported in the examined material from insufficient retrieved evidence. Preserve what was examined. An abstract supports only what it explicitly states. Metadata-only records contribute bibliographic information and coverage.
- A factual extraction, graph edge, or gap rationale must trace to an identifiable passage. Validate both resolution to the correct study, document version, page or abstract location, and offsets, **and** whether the cited text supports the claim. Mark unsupported fields unknown.
- Merge recognized preprint and published versions under one study ID while retaining provider IDs, publication type, peer-review status when known, and the precise version cited. Preserve ambiguous matches for review.
- Count a unique study as **attempted** when acquisition starts, even if access or parsing fails. Count it as **successfully analysed** when extraction completes and yields a validated content-level profile with supported evidence. Show the two counts, abstract-only analyses, and failures separately. Discovery hits and retries consume no additional study slots.

## Verification, budgets, and recovery

| Configurable study or workflow limit | Initial value |
| --- | --- |
| Initial unique studies | 25 |
| Candidate gaps | Up to 5 |
| Verification rounds shared across all candidates | 2 |
| Additional unique studies per round, across all candidates | Up to 10 |
| Total unique studies attempted per run | At most 45 |

Also bound model calls, tokens, elapsed time, and retries. Record model identity, calls, token use, estimated cost, and duration. Benchmark representative runs before setting monetary and elapsed-time defaults. Report incomplete provider searches explicitly. A failed search supplies no evidence that a gap exists.

The critic can **retain** a supported scoped claim, **refine** and recheck a narrowed claim, **reject** a claim addressed by a decisive counterexample, or return **uncertain** when the evidence is insufficient. Stop searching a candidate early when evidence is sufficient or decisive. A refinement creates a new revision. A decision on the old wording cannot validate the new one.

Advance the session's corpus version when new evidence is committed. Update the graph and reassess existing candidates before publishing. Reassessment can reuse stored evidence. Final decisions must identify the corpus version examined; unresolved candidates remain uncertain when budgets run out.

Persist committed stage checkpoints in SQLite. Resume interrupted jobs from the last committed stage. Use stable keys, idempotent writes, and unique study-attempt records so replay can finish partial work across files, SQLite, and Chroma. Reserve shared budget before dispatch. An interrupted external call may already have incurred cost: record the unresolved attempt before any bounded retry.

## Privacy and evaluation

Treat research ideas, provider records, and paper text as untrusted input. The controller chooses permitted tool destinations and enforces budgets. Validate document download destinations and redirects and bound transfer size and duration. Keep credentials in backend configuration and render external text safely in the dashboard.

Hosted inference can transmit research ideas, queries, and selected paper passages to the configured model service. Make that data flow visible before use. Local embeddings run on-device. Academic searches transmit queries to the selected discovery providers even with local inference. Keep secrets and raw private inputs out of routine logs.

Evaluate basic LLM, standard RAG, fixed sequential workflow, and adaptive agentic workflow. For the primary fixed-versus-adaptive comparison, hold the model, available tools, starting corpus, frozen searchable pool, and resource ceilings constant. Record actual consumption and corpus/configuration versions. Use live discovery for operational demonstrations.

Create small controlled fixtures with known counterexamples early. Use a manually labelled sample to measure extraction correctness and completeness, including facts missed by initial retrieval. Team members assess retrieval relevance, citation support, counterevidence detection, decision correctness, and gap usefulness, independently where feasible. Report latency and token consumption alongside quality, including uncertain outcomes and reviewer limitations.

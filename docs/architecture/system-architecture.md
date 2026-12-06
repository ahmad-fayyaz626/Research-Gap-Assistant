# System architecture

The Research Gap Discovery Assistant is a proposed modular monolith with a React frontend. FastAPI handles research requests and result delivery. LangGraph coordinates the workflow once orchestration is implemented. Engines own research behavior, while shared adapters handle models, literature retrieval, and storage.

![Hybrid architecture diagram with five research engines and separate paper analysis and retrieval paths](../images/hybrid-architecture.png)

## Research flow

| Step | Responsibility | Handoff |
| --- | --- | --- |
| 1. Discovery | Interpret the idea, preserve explicit constraints, query OpenAlex, deduplicate, and rank relevant papers. Target 20–30 where available. | Ranked papers, source IDs, attempted queries, and coverage outcome. |
| 2. Document processing | Acquire permitted PDFs where available, extract text, and preserve source locations. Fall back to abstracts where appropriate. | Versioned text with full-text, abstract-only, or unavailable status. |
| 3. Research understanding | Analyze each paper independently and store structured profiles. In a separate RAG path, index original text passages for later evidence retrieval. | Paper profiles and searchable passages joined by stable paper and document IDs. |
| 4. Research comparison | Compare methods, datasets, metrics, findings, and limitations. Build a knowledge graph of documented relationships. | Comparison tables, graph, and observations linked to evidence. |
| 5. Gap discovery | Turn supported patterns into scoped candidates and retrieve source passages when more context is needed. | Candidate gaps with rationale, scope, and initial evidence. |
| 6. Evidence verification | Search for supporting, conflicting, and neutral evidence. Reuse discovery, document processing, and analysis under run limits. | A decision for each candidate, with evidence, search coverage, and rationale. |
| 7. Report | Present papers, comparisons, graph, gaps, evidence, uncertainties, and questions derived from retained gaps. | Results for the dashboard, including partial coverage where applicable. |

## Data and decision boundaries

- **Structured records.** SQLite holds application and research records. ChromaDB indexes passages for retrieval and can be rebuilt from the retained source text and metadata. Workflow state carries artifact identifiers, stage outcomes, and remaining budgets.
- **Provenance.** The proposed shared evidence reference connects a claim to a paper, document version, and passage location. A paper profile or graph edge can reference the same evidence as a candidate gap. A resolvable citation and a passage that actually supports a claim require separate checks.
- **Agent behavior.** The LLM can propose queries, structured observations, or a next action. Application logic validates outputs and enforces tool permissions and limits. During verification, a direct counterexample can lead to rejection or refinement. A refinement changes the claim and requires a new check. Insufficient evidence or coverage can produce an uncertain outcome.
- **Client boundary.** The frontend presents state from FastAPI and renders the graph with Cytoscape.js. Engine logic, provider credentials, and evidence decisions stay in the backend. For the local demo, job execution and restart semantics are open decisions.

## Build and review sequence

| Specs | Capability and proof |
| --- | --- |
| [001](../../specs/001-research-discovery/spec.md) | Verify discovery with fixtures for invalid input, duplicates, missing metadata, provider failures, and partial coverage. |
| 002–004 | Process source documents, extract paper profiles, and retrieve original passages. Demonstrate that a reference still resolves to its source. |
| 005–007 | Compare a small corpus, propose a gap, and demonstrate how a counterexample changes its outcome. |
| 008–010 | Integrate orchestration, backend API, and frontend. Verify the complete workflow on a small corpus before scaling. |

For evaluation, compare the hybrid workflow with a standalone LLM and standard RAG. A fixed workflow with the same model and comparable search budgets is a proposed additional baseline for measuring the effect of adaptive verification.

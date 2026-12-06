# Backend structure and module organization

This blueprint describes where work belongs as each feature is approved. See the [system architecture](system-architecture.md) for the research flow and the [technology stack](tech-stack.md) for tool choices.

```text
backend/
├── pyproject.toml                 # Backend dependencies and tool configuration
├── uv.lock                        # Resolved Python dependencies
├── app/
│   ├── main.py                    # FastAPI application setup and route registration
│   ├── core/                      # Settings, model adapter, logging, shared errors
│   ├── schemas/                   # Typed input, output, and evidence contracts
│   ├── engines/
│   │   ├── research_discovery/     # Intent, queries, OpenAlex adapter, dedupe, ranking
│   │   ├── research_understanding/ # Per-paper extraction and batch coordination
│   │   ├── research_comparison/    # Comparison and knowledge graph construction
│   │   ├── gap_discovery/           # Candidate generation and filtering
│   │   └── evidence_verification/  # Targeted search, assessment, refinement
│   ├── document_processing/        # Acquisition, parsing, and source locations
│   ├── rag/                        # Chunking, embeddings, indexing, retrieval
│   ├── database/
│   │   └── repositories/          # Structured record persistence
│   ├── workflows/                  # Workflow state, nodes, and routing
│   ├── services/                   # Research-run and report use cases
│   └── api/routes/                 # Transport validation and HTTP responses
└── tests/
    ├── unit/                       # Logic tested independently of providers
    ├── integration/                # Contract and component handoff tests
    └── fixtures/                   # Repeatable inputs and provider responses
```

## Ownership and dependencies

| Area | Owns | Boundary |
| --- | --- | --- |
| API and services | Request lifecycle, job status, report assembly | Routes call services. HTTP types stay at the API boundary. |
| Workflows | Stage transitions, budgets, retry routing, and partial completion | Workflow nodes invoke typed engine operations. Engines can be tested without LangGraph or FastAPI. |
| Engines | Research behavior and task-specific prompts | Engines use shared contracts and explicitly supplied adapters. Verification reuses earlier components rather than duplicating them. |
| Data and providers | SQLite records, document acquisition, model calls, OpenAlex, and retrieval | Adapters map external data to internal contracts. Repositories own storage details. |
| Tests | Behavior and cross-component handoffs | Use recorded or simulated dependencies for repeatable checks. Keep any live provider smoke test separate. |

## First implementation boundary

[SPEC-001](../../specs/001-research-discovery/spec.md) starts with the discovery engine and its typed contracts, provider adapter, and tests. The [implementation plan](../../specs/001-research-discovery/plan.md) identifies its dependencies. Add each module when an approved task needs it.

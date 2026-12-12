# Specs by engine

The spec number matches the engine number. The [roadmap](../ROADMAP.md) controls build order and dependencies.

| Engine | Spec folder | Responsibility | Status (2026-12-12) |
| --- | --- | --- | --- |
| 1 | [001 — Research Discovery](001-research-discovery/spec.md) | Find, deduplicate, and rank studies (`RD-01`–`RD-09`, `RD-12`). | Implemented |
| 2 | [002 — Research Understanding](002-research-understanding/spec.md) | Extract a paper profile with citations (`RU-01`–`RU-07`). Its Milestone 4 prerequisites are [document processing](002-research-understanding/document-processing/spec.md) (`DP-01`–`DP-08`) and [RAG](002-research-understanding/rag/spec.md) (`RG-01`–`RG-07`). | Implemented; production acceptance open |
| 3 | [003 — Research Comparison](003-research-comparison/spec.md) | Compare validated profiles and build the evidence-linked graph (`RC-01`–`RC-07`). | Implemented; real-data audit open |
| 4 | [004 — Gap Discovery](004-gap-discovery/spec.md) | Give the novelty verdict, then propose up to five grounded literature gaps (`GD-01`–`GD-07`). | Implemented on the fast path |
| 5 | [005 — Evidence Verification](005-evidence-verification/spec.md) | Challenge candidate gaps and record decisions against a specific corpus version (`EV-01`–`EV-09`). | Implemented (EV-T00 to EV-T13, branch `feature/engine-5`); EV-T13 live validation pending |

The engines run today through the **[decision-first fast path](platform/decision-first/spec.md)** (`DF-01`–`DF-09`). After a discovery job, it chains Engines 2–4 in one command, uses at most 18 Luna calls, and records its budget, tests and live runs.

The [research foundation](000-research-foundation/spec.md), [local job lifecycle](000-local-job-lifecycle/spec.md), and [platform work](platform/README.md) support multiple engines. Platform work covers the decision-first path, workflow orchestration, the backend API, the frontend dashboard, and the Milestone 9 controlled evaluation. Each feature keeps `spec.md`, `plan.md`, `tasks.md`, and `verification.md` aligned with [ARCHITECTURE.md](../ARCHITECTURE.md).

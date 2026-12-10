# Specs by engine

The spec number matches the engine number. The [roadmap](../ROADMAP.md) controls build order and dependencies.

| Engine | Spec folder | Responsibility |
| --- | --- | --- |
| 1 | [001 — Research Discovery](001-research-discovery/spec.md) | Find, deduplicate, and rank studies (`RD-01`–`RD-09`). |
| 2 | [002 — Research Understanding](002-research-understanding/spec.md) | Extract a paper profile with citations (`RU-01`–`RU-07`). Its Milestone 4 prerequisites are [document processing](002-research-understanding/document-processing/spec.md) (`DP-01`–`DP-08`) and [RAG](002-research-understanding/rag/spec.md) (`RG-01`–`RG-07`). |
| 3 | [003 — Research Comparison](003-research-comparison/spec.md) | Compare validated profiles and build the evidence-linked graph (`RC-01`–`RC-07`). |
| 4 | [004 — Gap Discovery](004-gap-discovery/spec.md) | Propose scoped candidate gaps from comparison and evidence (`GD-01`–`GD-07`). |
| 5 | [005 — Evidence Verification](005-evidence-verification/spec.md) | Challenge candidate gaps and record decisions against a specific corpus version (`EV-01`–`EV-09`). |

The [research foundation](000-research-foundation/spec.md), [local job lifecycle](000-local-job-lifecycle/spec.md), and [platform work](platform/README.md) (workflow orchestration, backend API, frontend dashboard, and Milestone 9 controlled evaluation) support multiple engines. Each feature keeps `spec.md`, `plan.md`, `tasks.md`, and `verification.md` aligned with [ARCHITECTURE.md](../ARCHITECTURE.md).

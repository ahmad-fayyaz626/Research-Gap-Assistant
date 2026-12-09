# Workflow Orchestration

Shared platform package connecting Engines 1–5 and Milestone 4 inside the single-job local worker using LangGraph, deterministic controller checks, SQLite stage checkpoints, and a run-wide budget ledger.

- [Specification](spec.md) — Requirements (`WO-01`–`WO-07`) and acceptance criteria.
- [Implementation plan](plan.md) — Unified LangGraph state machine, global budget ledger, and SQLite migration design.
- [Task list](tasks.md) — Ordered implementation slices.
- [Verification checklist](verification.md) — End-to-end replay, compatibility, and budget gates.

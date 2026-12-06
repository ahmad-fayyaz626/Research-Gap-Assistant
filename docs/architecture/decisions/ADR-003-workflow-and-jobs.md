# ADR-003 — Bounded workflow and job execution

**Status:** Proposed

**Context.** Research runs can take several steps and require more searches when evidence is sparse or conflicting. They need clear termination and coverage reporting.

**Decision.** Keep engines callable on their own. Integrate them through LangGraph when orchestration is implemented. The application validates proposed actions and controls allowed tools, budgets, retries, and stop conditions. The workflow records stage outcomes and reports partial runs explicitly.

**Trade-off.** Bounded routing makes behavior easier to test and review. A persistent queue or worker can support restart recovery but introduces another operational dependency. Keep the execution mechanism, cancellation guarantees, and restart behavior open until the orchestration and API specs are reviewed.

**Revisit when** the team defines shared deployment requirements and measures real job duration, concurrency, or recovery needs.

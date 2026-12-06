# Team conventions

Use spec-driven agentic AI development. Start with the [architecture guide](architecture/README.md), then open the active feature. For now that is [SPEC-001](../specs/001-research-discovery/spec.md).

| Stage | Artifact | Team checkpoint |
| --- | --- | --- |
| Define | `spec.md` | Agree on behavior, scope, and measurable requirements. Record open choices instead of assuming them. |
| Design | `plan.md` | Review boundaries, data handoffs, trade-offs, and dependencies. Record cross-feature choices in an ADR. |
| Assign | `tasks.md` | Name an owner and reviewer for each task and agree on dependency order. |
| Build and verify | `verification.md` | Implement only approved tasks. Run the mapped checks and record the revision, commands, actual results, and unresolved failures. |
| Advance | Review in `verification.md` | The team reviews test evidence and approves the handoff before the next spec starts. |

For AI-assisted work, give the coding agent the approved spec, plan, task, verification checks, and relevant ADRs. Ask it to flag requirements that conflict or need a decision. Review generated code and test output before accepting changes. Keep each change small enough for another teammate to explain and reproduce.

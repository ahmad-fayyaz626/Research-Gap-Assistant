# SPEC-005 — Engine 5: Evidence Verification (Critic & Reconciliation)

Milestone 7 work package. It challenges [Engine 4](../004-gap-discovery/spec.md) candidate gaps with bounded supporting and counterexample searches, updates the corpus and the [Engine 3](../003-research-comparison/spec.md) graph, and reassesses every candidate. It then records a final `Decision` against the exact corpus version examined. It runs as an opt-in command after the decision-first fast path.

- [Specification](spec.md): requirements `EV-01` to `EV-09`, amendment EV-A to EV-F, planning review F1 to F7 and EV-G to EV-N.
- [Implementation plan](plan.md): the run flow, reuse map, layout, contracts, ledger keys and failure handling.
- [Task list](tasks.md): EV-T00 to EV-T11, in dependency order.
- [Per-task folders](tasks/): each holds a `task.md` (what to build) and an `evaluation.md` (how it is tested and the recorded results).
- [Verification checklist](verification.md): the milestone checks EV-V01 to EV-V05 and the merge checklist.

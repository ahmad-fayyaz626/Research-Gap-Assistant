# SPEC-001 — Team Tasks

**Status:** Draft for review

The team assigns an owner and a different reviewer to each task before work starts. Each change should reference its task and relevant requirements, include the checks it ran, and flag any spec decision it depends on. Use [spec.md](spec.md) for requirements, [plan.md](plan.md) for design, and [verification.md](verification.md) for check IDs.

| ID | Task | Depends on | Ready for review when |
| --- | --- | --- | --- |
| RD-T-01 | Review requirements and agree on the discovery contracts, outcome definitions, and verification fixtures. | Team approval of the specification direction | Decisions are recorded, the document-processing handoff is reviewed, and assigned work has an owner and reviewer. |
| RD-T-02 | Implement intake validation and structured intent/query planning behind a configurable model boundary. | RD-T-01 and approved input and fallback policies | Invalid or unclear ideas trigger no search, and query plans preserve explicit constraints. Checks RD-V-01 and RD-V-02 pass. |
| RD-T-03 | Implement bounded OpenAlex retrieval and search provenance. | RD-T-01 and approved search budgets | Successful pages are traceable. Fixtures cover provider errors, rate limits, and interruptions. Checks RD-V-03 and RD-V-07 pass at the adapter boundary. |
| RD-T-04 | Normalize paper metadata and consolidate confirmed duplicates. | RD-T-01 and approved identity policy | Missing values stay explicit, conflicting IDs are reported, and merged records retain query references. Check RD-V-04 passes. |
| RD-T-05 | Implement eligibility filtering and relevance ranking. | RD-T-04 and approved relevance policy | The list honors eligibility and target size, ties are stable, and a comparison with provider order is recorded. Check RD-V-05 and criterion RD-SC-05 are evaluated. |
| RD-T-06 | Connect the engine stages and build the result and coverage summary. | RD-T-02, RD-T-03, RD-T-04, RD-T-05 | End-to-end fixtures demonstrate success, sparse results, partial coverage, outright failure, and untrusted-input handling. Recheck RD-V-01 through RD-V-08 at their appropriate boundaries. |
| RD-T-07 | Run the verification suite and prepare the team handoff. | RD-T-06 | Record the tested revision, commands, observations, and any failures in verification.md. The team reviews the evidence before approving SPEC-002. |

RD-T-02, RD-T-03, and RD-T-04 can proceed independently once the contracts and the applicable policies are approved. Coordinate changes to shared contracts through RD-T-01 so parallel work stays compatible.

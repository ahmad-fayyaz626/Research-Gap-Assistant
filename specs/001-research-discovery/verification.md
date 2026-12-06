# SPEC-001 — Verification

**Status:** Draft for review

This document defines how to verify [spec.md](spec.md). The team reviews the [design](plan.md) and [task sequence](tasks.md) before implementation. Run the feature checks after implementation and record the results before advancing to SPEC-002.

## Acceptance scenarios

| Story | Given / When / Then |
| --- | --- |
| RD-US-01 | **Given** a clear idea with an explicit date constraint and at least 30 eligible, distinct matches, **when** discovery succeeds, **then** it preserves the constraint and returns an ordered list of 20–30 papers with search provenance. |
| RD-US-02 | **Given** a blank idea, **when** it is submitted, **then** the result identifies the input problem and makes zero OpenAlex calls. If a nonblank idea cannot be interpreted reliably, the result identifies what needs clarification. |
| RD-US-03 | **Given** the same OpenAlex work appears in multiple queries and one record lacks an abstract, **when** results are consolidated, **then** the work appears once, its contributing queries remain traceable, and any unavailable abstract is marked missing. Two works with similar titles and inconclusive identity evidence remain separate. |
| RD-US-04 | **Given** a completed search with six eligible papers, **when** it ends, **then** it returns those six and reports insufficient results. **Given** an interrupted search with six usable papers, **then** it reports partial coverage and the interruption reason. |
| RD-US-05 | **Given** OpenAlex indicates a retry delay, **when** continuing would exceed the search budget, **then** the run ends with a rate-limit reason and any usable papers. If a provider failure prevents any usable search result, the outcome is a failure distinguishable from a completed zero-match search. |
| RD-US-06 | **Given** a result with an OpenAlex ID and source link but no DOI or access location, **when** it meets the eligibility policy, **then** it remains usable and the missing fields are explicit. |

## Edge cases and failure scenarios

| Scenario | Expected behavior |
| --- | --- |
| Missing or whitespace-only idea | Return invalid input before searching. |
| Ambiguous topic or conflicting constraints | Explain what needs clarification before searching when the ambiguity prevents a faithful interpretation. |
| Missing DOI, year, abstract, authors, or access location | Mark unavailable fields. Retain otherwise eligible, identifiable records. If a missing value prevents verification of an explicit constraint, report that limitation and exclude the record from confirmed matches. |
| Missing usable identity or conflicting source IDs | Exclude untraceable records with a reported reason. Preserve conflicting traceable records when identity cannot be resolved safely. |
| Search succeeds with zero matches | Return a completed search with zero papers, the attempted scope, and insufficient results. |
| OpenAlex times out, fails, or returns unusable data | Preserve usable results if available, report partial coverage when work was interrupted, or report failure if no usable search could be completed. |
| Rate limit or run budget exhausted | Respect any retry delay and remain within the budget. Return any usable papers with the limiting condition and affected coverage. |
| Intent or query generation fails for valid input | Report a processing failure if no faithful search can be performed. Whether a fallback is required is pending review. |

## Measurable success criteria

| ID | Verification measure |
| --- | --- |
| RD-SC-01 | Every invalid-input case in the acceptance fixtures causes zero OpenAlex calls and returns an actionable reason. |
| RD-SC-02 | A controlled fixture with at least 30 eligible distinct candidates yields 20–30 ranked papers, zero confirmed duplicate pairs, and zero known violations of explicit constraints. |
| RD-SC-03 | Every returned paper in the acceptance fixtures has traceable identity and query provenance. No fixture with missing metadata acquires an invented value. |
| RD-SC-04 | Every simulated timeout, provider outage, or rate limit ends within the configured limits. The zero-match, insufficient, partial, and failure fixtures each produce the expected distinct outcomes. |
| RD-SC-05 | Measure Precision@10 on labeled AI/CS discovery topics against OpenAlex provider order using the same candidate pool. The release threshold and treatment of lists shorter than ten are pending review. |

## Acceptance criteria

- [ ] The happy path passes RD-US-01 and verifies RD-SC-02.
- [ ] Invalid and ambiguous inputs pass RD-US-02 and RD-SC-01.
- [ ] Duplicate, conflicting, and incomplete metadata cases pass RD-US-03, RD-US-06, and RD-SC-03.
- [ ] Completed sparse and zero-match searches, interrupted searches, API failures, and rate limits pass RD-US-04, RD-US-05, and RD-SC-04.
- [ ] The relevance evaluation policy and threshold are approved and the engine meets RD-SC-05.
- [ ] The document-processing handoff is reviewed against the shared data models, and applicable project-wide requirements are mapped when available.

## Requirement coverage

| Check | Scenario and expected result | Requirements |
| --- | --- | --- |
| RD-V-01 | Submit missing, blank, malformed, ambiguous, and conflicting inputs. Check invalid or clarification outcomes and zero search calls. | RD-FR-001 |
| RD-V-02 | Use a topic with an explicit constraint and an inferred synonym. Check intent, concept and query traceability, and preservation of the constraint through refinement. | RD-FR-002, RD-FR-003 |
| RD-V-03 | Return works from multiple queries. Check recorded filters, query outcomes, retrieval times, and source references in the handoff. | RD-FR-004, RD-FR-010 |
| RD-V-04 | Supply repeated IDs, equivalent DOIs, similar titles, conflicting IDs, and missing fields. Check supported merges, preserved provenance, distinct ambiguous records, and explicit missing values. | RD-FR-005, RD-FR-006, RD-FR-010 |
| RD-V-05 | Mix relevant, unrelated, and constraint-violating works. Check eligibility, rank order, and the 20–30 target. Repeat with fixed inputs and tied records to check stable ordering. | RD-FR-007, RD-FR-008, RD-NFR-004 |
| RD-V-06 | Compare completed short and zero-match searches with interruptions and processing or provider failures. Check distinct outcomes, accurate reasons, and preservation of usable results. | RD-FR-008, RD-FR-009 |
| RD-V-07 | Simulate rate limits, timeouts, and exhausted budgets. Check retry delays, termination within configured limits, and visible coverage limitations. | RD-FR-004, RD-FR-009, RD-NFR-001, RD-NFR-002 |
| RD-V-08 | Supply instruction-like text in research ideas and paper metadata. Check that permissions, budgets, and tool destinations remain fixed and that returned errors exclude fixture secrets. | RD-NFR-003 |

## Review record

- [ ] The team approves the requirements, design, and task sequence and resolves the decisions needed for implementation.
- [ ] Teammates run the checks against the same revision and record the commands, outcomes, and remaining failures or blocked criteria.
- [ ] The team reviews the results and approves the handoff before work moves to SPEC-002.

Feature checks are pending implementation.

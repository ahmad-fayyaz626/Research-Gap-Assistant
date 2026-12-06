# Milestone 1 — Research foundation

A teammate should be able to load a fixed research example, trace a claim back to the exact passage, and see what changes when new evidence enters the corpus.

- Define shared shapes for the research session, studies and paper versions, source documents and passages, extracted facts, gap revisions, and decisions.
- Freeze a small synthetic starting corpus and a larger pool with a known counterexample, an abstract-only source, an unknown field, and a linked preprint and publication.
- Keep unknowns explicit. Verify that citations point to the intended study, document, and exact span. Provide a review rubric for humans to assess what the words support.
- Reject inconsistent fixtures, including cross-session documents and decisions citing evidence outside the corpus version they evaluated.

The acceptance path is offline. A deterministic contract check validates the example and expected labels. A real search, model decision, API, and worker belong to later milestones.

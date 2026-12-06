# Milestone 1 — Plan

Use the Python package layout proposed in SPEC-001. Put the shared Pydantic contracts under `src/research_gap/`. Keep the versioned synthetic data and its expected results in `evaluation/datasets/`.

A session owns its research records. One study can have several paper versions. A document belongs to one exact version, and a passage points to a page or abstract and character offsets in that document. A corpus snapshot lists its documents. A candidate revision and a decision each reference the corpus they used.

Run a small command-line check against the fixture so teammates have one shared entry point. Tests exercise the command and mutate copies of the fixture to make sure bad links are rejected. See the [architecture](../../ARCHITECTURE.md) for the approved boundaries.

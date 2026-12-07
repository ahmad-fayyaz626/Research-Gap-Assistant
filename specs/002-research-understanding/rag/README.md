# Passage Indexing and Retrieval (Local RAG)

Milestone 4 work package that chunks, embeds locally, and indexes stored `SourceDocument` text into persistent ChromaDB and exposes the scoped retrieval port for [Engine 2](../spec.md) and [Engine 5](../../005-evidence-verification/spec.md).

- [Specification](spec.md) — Requirements (`RG-01`–`RG-07`) and acceptance criteria.
- [Implementation plan](plan.md) — Chunking, offset invariants, ChromaDB layout, and retrieval port.
- [Task list](tasks.md) — Ordered implementation slices.
- [Verification checklist](verification.md) — Offline and index-rebuild gates.

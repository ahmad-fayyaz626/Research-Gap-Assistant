# ADR-002 — SQLite and ChromaDB

**Status:** Proposed

**Context.** Structured research records need stable identities and source relationships. Passage retrieval has a different access pattern and its index needs to be rebuildable.

**Decision.** Start with SQLite for structured application and research data, ChromaDB for passage retrieval, and local storage for permitted source documents. Join records using stable paper, document, and passage identifiers.

**Trade-off.** Local stores minimize setup. The team needs an explicit policy for missing documents and interrupted indexing so reports do not imply evidence is present when it is unavailable. A shared database and remote object storage add operational work but could fit a multi-user deployment.

**Revisit when** concurrent writes, access isolation, data retention, or shared hosting requirements exceed the local demo design.

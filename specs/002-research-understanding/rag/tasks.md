# Passage Indexing and Retrieval — implementation tasks

**Status:** Implemented with persistent ChromaDB and verified with the pinned local BGE model. See [verification](verification.md) for the token-aware chunking checks.

Tasks are listed in dependency order.

| Task | Depends on | Deliverable and pass condition | Verification |
| --- | --- | --- | --- |
| RG-T01 · Contracts & SQLite passage tables | DP-T01, RU-T01 | Define `rag/contracts.py` (`ChunkConfig`, `IndexStatus`, `RetrievalQuery`, `RetrievalOutcome`, `PassageRetriever`) and additive `passages` / `document_indexes` tables. Verify fresh and existing DB migrations. | `test_vector_store.py` |
| RG-T02 · Span-exact deterministic chunker | RG-T01 | Use the encoder's tokenizer for page and abstract chunking with bounded overlap and paragraph breaks. Assert exact offsets, stable IDs, token budgets including special tokens, and unchanged study counts. | `test_rag.py`, `test_token_chunking.py` |
| RG-T03 · Local embedder adapter | RG-T01 | Extract shared local `SentenceTransformer` wrapper (`local_files_only=True`) usable by both discovery ranking and RAG indexing, plus deterministic fake embedder for offline tests. | `test_vector_store.py` |
| RG-T04 · Persistent ChromaDB store & isolation | RG-T01–T03 | Implement persistent ChromaDB upserts and scoped retrieval filtering strictly by `session_id`, `study_id`, `version_id`, `document_id`, and `corpus_id`, hydrating quotes from SQLite. | `test_vector_store.py` |
| RG-T05 · Bounded fallback & neighbor retrieval | RG-T04 | Support `exclude_passage_ids` filtering, expanded `top_k`, and SQLite `ordinal`-based `neighbor_passages` lookup within the same `document_id`. | `test_vector_store.py` |
| RG-T06 · Partial failure handling & index rebuild | RG-T04 | Guarantee failed Chroma writes never commit `status="indexed"`, isolate per-document errors, and prove wiping ChromaDB + running `rebuild_index()` restores exact retrieval outputs. | `test_rebuild.py` |
| RG-T07 · Acquisition → RAG → Engine 2 handoff test | DP-T07, RG-T05, RG-T06 | Index the Milestone 4 handoff fixture and verify direct retrieval, missed-fact fallback retrieval, `no_index` on `metadata_only`, and exact span citation resolution for `RU-T02`. | `test_handoff.py` |

## Acceptance review

- Verify the downloaded MiniLM snapshot, opt-in ordering, scope, replay, full token accounting, and atomic baseline fallback. Report diagnostic per-field improvements, regressions, and CPU/memory costs before any default-policy change.

- Build deterministic field queries from runtime metadata and scoped FTS5 indexes from committed passages.
- Apply conservative bibliography exclusions and expose bounded candidate, expansion, and validated text review steps.
- Compare rank policies and record diagnostic coverage, latency, resource usage, and failures. Hold the 18-study cohort for a separately locked policy.

| Specification | Tasks supplying evidence |
| --- | --- |
| RG-01, RG-02 · Exact span offsets and deterministic chunking | RG-T02, RG-T07 |
| RG-03 · Local-only pinned embeddings | RG-T03 |
| RG-04, RG-05 · Session/version/corpus isolation and broadened fallback | RG-T04, RG-T05, RG-T07 |
| RG-06, RG-07 · Atomic readiness, failure isolation, rebuildability | RG-T01, RG-T06 |

Close Milestone 4b after offline tests, Chroma rebuild verification, and Engine 2 (`RU-T02`) handoff checks pass and are recorded in [verification.md](verification.md).

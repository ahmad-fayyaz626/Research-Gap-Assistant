# Passage Indexing and Retrieval — implementation plan

**Status:** Implemented with persistent ChromaDB and the locked hybrid retrieval policy. This is the original plan; for the code as built see [tasks.md](tasks.md), [verification.md](verification.md) and the [hybrid retrieval plan](hybrid-retrieval-plan.md).

## Delivery boundary

Milestone 4b bridges [Document Processing](../document-processing/spec.md) and [Engine 2](../spec.md) (and later [Engine 4](../../004-gap-discovery/spec.md) and [Engine 5](../../005-evidence-verification/spec.md)). Agree on `PassageRetriever` and `RetrievalOutcome` contracts with the Engine 2 owner first (`RU-T01`), then implement chunking, SQLite passage persistence, and persistent ChromaDB behind that port. Offline tests substitute a deterministic hash/vector fake embedder so the core suite needs zero large model downloads; an opt-in local-weights test validates real `SentenceTransformer` wiring.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | Sentence/paragraph boundary chunking, deterministic `uuid5` IDs, `hashlib` config hashes, and SQLite transactions. |
| Pydantic | Validate `ChunkConfig`, `Passage`, `RetrievalQuery`, `RetrievedPassage`, and `RetrievalOutcome`. |
| ChromaDB | `chromadb.PersistentClient` for local on-disk vector storage with metadata filtering and idempotent upserts. |
| Sentence Transformers | Local CPU embedding computation (`local_files_only=True`, pinned model/revision) matching Engine 1's ranker configuration. |
| `unittest` | Run chunker, scope-isolation, failure-rollback, and ChromaDB rebuild checks. |

```text
pyproject.toml                         declare ChromaDB and Sentence Transformers in the rag extra
src/research_gap/
  rag/
    __init__.py
    contracts.py                       ChunkConfig, IndexStatus, RetrievalQuery, RetrievalOutcome, PassageRetriever
    chunker.py                         deterministic span-preserving page and abstract chunker
    embedder.py                        shared local SentenceTransformer interface + fake test embedder support
    store.py                           SQLite passages/indexes repository + ChromaDB persistent adapter + rebuild
tests/rag/
  test_chunker.py                      span round-trip, boundary splitting, abstract vs page handling
  test_vector_store.py                 session/study/version/corpus isolation, exclusions, neighbor lookup
  test_rebuild.py                      failed vector write isolation and full Chroma wipe/rebuild recovery
  test_handoff.py                      end-to-end Document Processing -> RAG -> Engine 2 RU-T02 acceptance
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `ChunkConfig` | `max_tokens` (`400` content tokens), `overlap_tokens` (`50`), and a pinned encoder identity. Computes a versioned configuration key for idempotency. Keep short non-blank source spans. |
| `IndexStatus` | `session_id`, `job_id`, `study_id`, `version_id`, `document_id`, `status` (`indexed`, `skipped_no_text`, `failed`), `passage_count`, `config_hash`, and `error`. |
| `RetrievalQuery` | `session_id`, `job_id`, complete paper scope and/or `corpus_id`, `query`, `top_k` (`1..10`), and `exclude_passage_ids`. |
| `RetrievedPassage` | `passage: Passage`, `version_id`, `score: float`, and `rank: int`. Always hydrated from SQLite `passages` so stored quote text cannot drift. |
| `RetrievalOutcome` | `hits: tuple[RetrievedPassage, ...]`, `status` (`ok`, `no_index`, `error`), and `reason`. |

## Execution and persistence

1. **Chunk deterministically.** Read token offsets from the configured encoder's pinned tokenizer, with truncation disabled. Prefer blank-line paragraph and section boundaries, and re-tokenize each actual slice because splitting a word can change the count. Verify the encoder limit including special tokens before vector writes and rebuilds. The token policy uses a new configuration key so existing passage rows and their citations remain separate. A job with committed analysis stays bound to its original configuration.
2. **Persist passages in SQLite.** Upsert `passages (id PRIMARY KEY, document_id, study_id, page, start, end, quote, ordinal)` and create/update `document_indexes (document_id PRIMARY KEY, session_id, version_id, status, config_hash, passage_count, error)` with initial `status='pending'`.
3. **Embed and upsert into ChromaDB.** Encode passage quotes via the local `Embedder` and upsert `(ids, embeddings, metadatas)` into a persistent ChromaDB collection scoped by `config_hash`. Attach metadata `session_id`, `study_id`, `version_id`, `document_id`, and integer `page` (`0` sentinel for abstract, never returned directly since SQLite hydrates `Passage`). Only after upsert succeeds, commit `status='indexed'` in SQLite.
4. **Enforce query scope and hydration.** Translate `RetrievalQuery` into a ChromaDB `where` filter requiring `session_id` (plus `study_id`, `version_id`, `document_id` when supplied). Over-fetch cleanly if `exclude_passage_ids` or `corpus_id` filtering is active, intersect against `corpus_snapshots` in SQLite when `corpus_id` is supplied, and fetch final `Passage` objects from SQLite.
5. **Support neighbor expansion and rebuild.** Implement `neighbor_passages(document_id, passage_id, window=1)` using `ordinal` ordering in SQLite `passages`. Implement `rebuild_index(session_id=None)` by reading committed `source_documents` / `passages` from SQLite and repopulating ChromaDB deterministically.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| `metadata_only` or empty text | Commit `IndexStatus(status="skipped_no_text", passage_count=0)` without calling the embedder or writing ChromaDB entries. |
| ChromaDB write failure | Mark `document_indexes.status = 'failed'` with sanitized exception type; never leave the document marked `indexed` and continue siblings. |
| Local embedding model missing | Fail cleanly with `status="failed"` (`embedder_unavailable`) without corrupting SQLite `SourceDocument` rows. |
| Query for unindexed / `metadata_only` doc | Return `RetrievalOutcome(hits=(), status="no_index", reason=...)` so Engine 2 skips extraction without issuing LLM calls. |

Treat all passage texts as untrusted data; never log full passage text or user research ideas in routine diagnostic messages.

## Testing and verification

Run the optional MiniLM cross-encoder beside the locked baseline without changing the baseline files. Pin the public weight revision, load safetensors offline, and check complete query–passage pairs with the actual tokenizer before scoring. Compare 20, 50, and 100 candidates, and use matched query subsets for batch-size comparisons. Evaluate deadline fallbacks separately.

Add the lexical index as a transactionally published derivative of a committed passage generation. Reuse it across retries without modifying the source or dense index. Use paper-local BM25 statistics. Validate canonical section cues separately from retrieval ranks, and apply bibliography exclusions before candidate limits. Compare independent channel ranks and fusion on inspected data. Enable no cross-encoder before the 95% candidate coverage target has been measured and a model explicitly approved.

Verify span round-tripping across multi-page and abstract fixtures, strict session/version/corpus isolation, fallback retrieval with exclusions and neighbor windows, simulated ChromaDB partial failures, and full ChromaDB deletion + `rebuild_index()` recovery. Run a separate opt-in local-weights check against pinned `SentenceTransformer` weights.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/rag -v
```

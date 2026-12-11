# 002b — Passage Indexing and Retrieval (Local RAG)

**Status:** Implemented. See [verification.md](verification.md) for results and the [hybrid retrieval plan](hybrid-retrieval-plan.md) for the locked default policy.

## Start here

Passage indexing and retrieval sits between [Document Processing](../document-processing/spec.md) and the reasoning engines. It takes validated `SourceDocument` records, splits page or abstract text into offset-verified `Passage` chunks in SQLite, embeds them locally on-device, indexes them in session- and paper-scoped persistent ChromaDB, and exposes a scoped retrieval port to [Engine 2](../spec.md) and [Engine 5](../../005-evidence-verification/spec.md). It does not download files, parse PDFs, or call an LLM.

1. [Document Processing](../document-processing/spec.md) delivers `SourceDocument` records (`pages` or `abstract`).
2. Milestone 4b chunks, embeds, and indexes those texts cleanly into SQLite and ChromaDB. Start with the [task list](tasks.md) and use the [plan](plan.md) for ChromaDB and offset design.
3. [Engine 2](../spec.md) consumes the `PassageRetriever` port for per-field extraction and bounded fallback retrieval.

**Outcome.** Given `SourceDocument` records in a session, produce deterministic `Passage` slices that round-trip byte-for-byte to an accepted region, legacy page, or abstract. Region passages preserve the representation, physical page, and exact offsets. A chunk cannot cross a region boundary or a quarantined gap. Serve strictly scoped vector searches from a ChromaDB index rebuildable from SQLite.

## Scope and boundaries

This package delivers Milestone 4 passage indexing and local retrieval in the [roadmap](../../../ROADMAP.md). Follow [ARCHITECTURE.md](../../../ARCHITECTURE.md) for session/version scoping, on-device embeddings, rebuildable ChromaDB storage, and non-blocking error handling.

| Boundary | Responsibility |
| --- | --- |
| Document Processing → RAG | Supply session-scoped `SourceDocument` records (`availability`, `parsing`, `pages`, `abstract`) and `PaperVersion` IDs. |
| Span Chunker & SQLite | Split `pages` (or fallback `abstract`) into deterministic overlapping chunks with immutable `passage_id`, `1`-based `page` (or `None`), `start`, `end`, and verbatim `quote`. |
| Local Embedder & ChromaDB | Embed passage texts on-device using pinned local `SentenceTransformer` weights and upsert vectors with `(session_id, study_id, version_id, document_id)` metadata. |
| RAG → Engine 2 / 4 / 5 | Implement `PassageRetriever` supporting initial paper-scoped field search, bounded expanded fallback (`exclude_passage_ids`, `neighbor_passages`), and corpus-snapshot-filtered search. |

## Inputs and outputs

**Inputs.** `SourceDocument` records (`full_text`+`parsed`, or `abstract`), `ChunkConfig` (maximum content tokens, overlap tokens, pinned embedding model and revision), persistent ChromaDB directory, and scoped `RetrievalQuery` requests.

**Outputs.** Persist and return:

- Authoritative `Passage` rows in SQLite satisfying `contracts.py` constraints and exact substring equality (`source[start:end] == quote`).
- Per-document `IndexStatus` (`indexed`, `skipped_no_text`, `failed`), recording embedding model identity, chunk config hash, and passage count without altering `attempted_studies`.
- Ordered `RetrievalOutcome` payloads containing `RetrievedPassage` hits (`passage`, `version_id`, similarity `score`, `rank`), `status` (`ok`, `no_index`, `error`), and diagnostics.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| RG-01 | Preserve exact character offsets (`start` inclusive, `end` exclusive) into the stored `SourceDocument`. For `page >= 1`, `document.pages[page - 1][start:end] == passage.quote`; for `page is None`, `document.abstract[start:end] == passage.quote`. Reject any chunk failing round-trip verification before persistence. |
| RG-02 | Generate deterministic `passage_id` keys from `(document_id, page, start, end, chunk_config_hash)` so re-running indexing is idempotent. Index usable `abstract` text when `parsing != "parsed"` and `abstract` is non-empty; skip `metadata_only` documents cleanly (`skipped_no_text`) with zero embedder calls. |
| RG-03 | Run all embeddings locally on-device (`local_files_only=True`, pinned model and revision, `trust_remote_code=False`) through an injectable `Embedder` interface shared with Engine 1's ranker. Never transmit paper passages to external embedding APIs. |
| RG-04 | Enforce `session_id` isolation on every retrieval call. Paper-scoped queries must additionally filter strictly to `(study_id, version_id, document_id)` so passages from another version of the same study or another session never appear. Corpus-scoped queries must restrict hits to documents present in the requested `CorpusSnapshot`. |
| RG-05 | Support bounded fallback retrieval for Engine 2 (`RU-02`): callers can request broadened `top_k`, exclude previously examined `passage_id`s (`exclude_passage_ids`), or fetch adjacent `neighbor_passages` within the exact same `document_id`. |
| RG-06 | Commit `Passage` rows and mark a document index-ready in SQLite only after ChromaDB upserts succeed. Maintain rebuildability: wiping the ChromaDB directory and invoking `rebuild_index()` reconstructs identical collections and query results from SQLite `source_documents` and `passages`. |
| RG-07 | Isolate indexing and retrieval failures per document. An embedding failure or ChromaDB write error marks that document `status="failed"` with a safe diagnostic message while preserving sibling documents and leaving `attempted_studies` untouched. |
| RG-08 | Split and recheck exact source slices with the tokenizer of the configured local encoder. Use pinned `BAAI/bge-small-en-v1.5` revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` for initial verification. Count special tokens against the encoder's input capacity and reject an invalid budget or oversized input before embedding. Prefer paragraph or section breaks within the token window. Keep old passage IDs and index rows resolvable under their original configuration. |

## Acceptance criteria

The approved MiniLM experiment adds an opt-in ordering stage over a bounded prefix of the locked candidate order. Its local CPU inference receives only a field query and committed passage text. Any incomplete batch, token overflow, or expired reranking budget restores the original order for the field and records a reason. Citations and candidate generation keep their existing contracts.

The approved [hybrid retrieval plan](hybrid-retrieval-plan.md) adds ranking inputs derived from runtime paper metadata, a per-paper SQLite FTS5 index alongside Chroma, and a bounded progressive retrieval port. Ordinary field search excludes only confidently classified bibliography passages. The source, all committed citations, and the original dense index remain addressable. Report candidate union coverage separately from ranking and extraction coverage. Evaluate a fresh cohort only after the retrieval policy is locked.

Exercise these cases offline with a fake deterministic embedder, multi-page and abstract-only `SourceDocument` fixtures, and a temporary SQLite + ChromaDB directory, plus a separate opt-in test using local `SentenceTransformer` weights.

| Case | Observable result |
| --- | --- |
| Exact span round-trip (`RG-01`, `RG-02`) | Every indexed `Passage` from a multi-page PDF and a parse-failed abstract-fallback document slices back identically from `SourceDocument`. A `metadata_only` record creates zero passages and zero embedder calls. |
| Cross-session & cross-version isolation (`RG-04`) | Indexing identical text under `(session_1, study_1, version_1)` and `(session_1, study_1, version_2)` and `(session_2, study_1, version_1)` returns only `version_1` of `session_1` when queried for it. |
| Corpus snapshot filtering (`RG-04`) | Indexing a `discoverable` study in `expanded-v2` does not leak its passages into a corpus-scoped query pinned to `starting-v1`. |
| Broadened fallback retrieval (`RG-05`) | When a seeded fact ranks below initial `top_k`, calling `retrieve` with `exclude_passage_ids` or `neighbor_passages` returns the missed passage from the same document version. |
| Partial write rollback & rebuild (`RG-06`, `RG-07`) | Injecting a ChromaDB exception on document 2 of 3 leaves document 1 ready, document 2 marked `failed`, and document 3 ready. Deleting ChromaDB on disk and running `rebuild_index()` restores identical retrieval scores and IDs. |

## Proposed defaults

1. **Chunking window.** Allow up to `400` content tokens per passage with up to `50` content tokens of overlap, using exact offsets from the pinned tokenizer and preferring paragraph or section breaks. The two BGE special tokens bring a full default passage to at most `402` of `512` input tokens.
2. **Default retrieval limit.** Return `top_k=5` passages on initial field query and allow bounded expansion (`top_k <= 10` or `exclude_passage_ids`) within the caller's budget.
3. **Rebuild authority.** SQLite (`source_documents`, `passages`, `document_indexes`) is authoritative; ChromaDB is strictly a derived, rebuildable local vector store.

### Round A field reranking

Existing BM25 and BGE ranks determine a fused order within each five-result band after overlap removal. A caller may supply a focused question ahead of the standard field queries. Bibliography cues exclude recognized reference fragments from retrieval while preserving canonical text and direct review.

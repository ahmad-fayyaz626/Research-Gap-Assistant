# Passage Indexing and Retrieval — verification and handoff

**Status:** Planned. Implementation and tests have not run.

## How Local RAG works

```text
SourceDocument (pages or abstract)
  -> Span chunker (1-based page or None, exact start/end offsets)
  -> SQLite passages + local SentenceTransformer embeddings -> Persistent ChromaDB
  -> PassageRetriever port (strict session/version/corpus scoping + bounded fallback)
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| RG-V01 · Span round-trip | All chunked `Passage` objects from multi-page PDF and abstract-fallback documents slice back identically from `SourceDocument`. `metadata_only` skips embedding cleanly. | RG-01, RG-02 |
| RG-V02 · Scope & corpus isolation | Queries for `(session_1, study_1, version_1)` return zero hits from `version_2` or `session_2`. Queries pinned to `starting-v1` return zero hits from `expanded-v2`. | RG-04 |
| RG-V03 · Broadened fallback | Initial `top_k` miss followed by `exclude_passage_ids` or `neighbor_passages` retrieves the seeded passage from the exact same document version. | RG-05 |
| RG-V04 · Failure & Chroma rebuild | Simulated Chroma write failure marks that document `failed` while siblings stay `indexed`; deleting ChromaDB and calling `rebuild_index()` recovers identical hits and scores. | RG-06, RG-07 |
| RG-V05 · Milestone 4 → Engine 2 handoff | `AcquisitionBatchResult` fixture passes cleanly through RAG into Engine 2's `RU-T02` test scenarios. | RG-01–07 |

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

For the optional local-embedding check, set `RG_EMBEDDING_MODEL` and `RG_EMBEDDING_REVISION` to cached local weights and run the opt-in test module separately from offline CI.

## Record before merging

- [ ] Tested commit/revision, commands, and pass/fail counts recorded here.
- [ ] `PassageRetriever` port reviewed and signed off by Engine 2 and Engine 5 owners.
- [ ] `chromadb` dependency addition in `pyproject.toml` reviewed before merge.
- [ ] Limitations and local-model check results documented separately from the offline suite.

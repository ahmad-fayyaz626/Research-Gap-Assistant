# Passage Indexing and Retrieval — verification and handoff

**Status:** Implemented. Four focused checks passed with persistent ChromaDB 1.5.9.

The offline checks verify exact source slices, metadata-only skip, session and version scope, corpus snapshots, exclusions, neighbor retrieval, and partial-write isolation and replay. Rebuilding into a fresh Chroma directory restored the same fixture passage ID and score from SQLite. Deterministic vectors isolated the storage and retrieval behavior from model quality, and a separate constructor test verified that the shared Sentence Transformers adapter requests pinned local files, CPU execution, and disabled remote model code.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -p test_rag.py -v
```

## BGE offline CPU smoke test on 2026-12-09

This records the earlier character-based index. The token-aware verification below exercises the current index.

- **Model** `BAAI/bge-small-en-v1.5` at revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. The workspace cache contains the pinned Safetensors weights, tokenizer, and configuration files. The weights are 133,466,304 bytes with SHA-256 `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad`. [Hugging Face revision](https://huggingface.co/BAAI/bge-small-en-v1.5/commit/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)
- **Offline CPU** The existing `LocalSentenceEncoder` produced three normalized `float32` embeddings of 384 dimensions with PyTorch `2.15.0+cpu` and Sentence Transformers `5.7.0`.
- **Passage sizes** The 1,200-character prose sample used 261 tokens. The equally long dense sample used 602 tokens before truncation and exceeded the encoder's 512-token limit. The character limit alone cannot guarantee that a passage fits.
- **ChromaDB** The existing persistent cosine index accepted both real passage vectors and returned the relevant passage first in the two-passage fixture. The cosine scores were `0.8226` and `0.5627` on ChromaDB `1.5.9`. This smoke test leaves retrieval quality on a labeled corpus open.

The model and revision are inputs to the existing adapter and CLI. The smoke script is in the ignored `.local` directory. These are the commands used to run it from the repository root:

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path tests).Path)"
$env:HF_HUB_CACHE = (Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
.local/engine2-venv/Scripts/python.exe .local/bge-embedding-smoke.py
```

## Token-aware chunking verification on 2026-12-09

The configured encoder supplies both the token offsets and the input capacity. With the pinned BGE revision, the default is 400 content tokens and up to 50 content tokens of overlap. BGE adds two special tokens, leaving each default passage at or below 402 input tokens. The index rechecks the exact passage before embedding and explicitly fails if a token budget or passage exceeds the encoder limit. The token policy has its own index key and preserves prior index rows under their original keys. For Engine 2 CLI runs, use `--max-passage-tokens` and `--passage-overlap-tokens` to change the policy. A committed analysis is bound to its original configuration.

The full offline suite passed all **77 tests**, including three checks with the pinned BGE model and an Engine 2 workflow check for study deduplication. The BGE checks covered normal prose with a section break, token-dense scientific notation, a long paragraph, and Unicode mathematics. They verified exact source slices, page numbers, stable passage IDs, and bounded overlap. The 600-token abstract produced two passages with exactly 50 shared tokens. Both resolved to the same version and original character offsets through persistent ChromaDB. The workflow fixture repeated a supported fact in overlapping passages and still recorded one attempted and one analyzed study after replay. An oversized input and a configuration that left too little room for special tokens were rejected before vector writes.

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
$env:HF_HUB_CACHE = (Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:RG_TEST_PINNED_BGE = '1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
```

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

Hybrid acceptance includes legacy SQLite backfill, idempotent reuse, failed lexical build recovery, paper-local BM25 statistics, exact version and corpus scopes, bibliography retention in source storage, and bounded progressive evidence review. The fresh study cohort stays sealed during diagnostic ranking selection.

## Hybrid retrieval diagnostic results

The [MiniLM experiment](minilm-experiment.md) uses the same frozen diagnostic datasets and candidate generator. The baseline remains the default after evaluating the reranking quality and cost. The fresh cohort remains reserved.

The locked Engine 2 policy generates up to three deterministic queries per field from the actual paper record and abstract. It uses the BGE query instruction for dense candidate generation and ranks lexical candidates first, with dense candidates available to fill short or unavailable lexical results. It can read up to 100 candidates per query per channel, then checkpoints the exact passage order before the mock extraction stage. [Policy lock](../../../evaluation/datasets/hybrid-retrieval-policy-v1-lock.json)

| Dataset | Available and indexed | Candidate union | Selected top-20 evidence coverage | Recall@5 | Recall@10 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 12-paper diagnostic | 67/70 | 67/70 | 48/70 | 32/70 | 40/70 | .290 |
| Five-paper pilot | 27/30 | 27/30 | 14/30 | 8/30 | 11/30 | .229 |
| Combined | 94/100 | 94/100 | 62/100 | 40/100 | 51/100 | .272 |

All 94 indexed labels were present in the union. End-to-end candidate coverage was 94%, one point below the 95% engineering target. Six labels were unavailable from extraction, and 43 indexed labels did not reach the first ten results. A reranker restricted to the current top 20 could see at most 62/100 labels. The 85% final Recall@10 target was not met on either diagnostic dataset; fresh performance remains unmeasured.

| Ablation | Diagnostic candidate coverage | Pilot candidate coverage | Diagnostic R@5 / R@10 / MRR@10 | Pilot R@5 / R@10 / MRR@10 |
| --- | ---: | ---: | --- | --- |
| Old worker dense, generic field | — | — | 0/70 / 0/70 / .000 | 1/30 / 2/30 / .021 |
| Dense with field expansion | 65/70 | 25/30 | 14/70 / 27/70 / .123 | 1/30 / 2/30 / .038 |
| BM25 with field expansion | 63/70 | 27/30 | 32/70 / 40/70 / .290 | 8/30 / 11/30 / .229 |
| Section hints alone | 0/70 | 0/30 | 0/70 / 0/70 / .000 | 0/30 / 0/30 / .000 |
| Equal RRF | 66/70 | 27/30 | 33/70 / 42/70 / .264 | 3/30 / 6/30 / .067 |
| Equal RRF with section hints | 66/70 | 27/30 | 33/70 / 42/70 / .264 | 3/30 / 6/30 / .067 |
| Lexical-weighted RRF 2:1 | 66/70 | 27/30 | 34/70 / 43/70 / .282 | 4/30 / 8/30 / .087 |
| Dense-weighted RRF 2:1 | 66/70 | 27/30 | 30/70 / 41/70 / .237 | 3/30 / 6/30 / .065 |
| Selected BM25-first, with instructed dense backfill | 67/70 | 27/30 | 32/70 / 40/70 / .290 | 8/30 / 11/30 / .229 |

BM25-first tied lexical-weighted RRF at 51/100 combined Recall@10 and had higher combined MRR@10 (.272 vs .223). RRF helped some of the 12-paper queries and lost more pilot hits. The depth-50 unprefixed union held 92/100 labels. Depth 100 recovered one more, and the BGE instruction recovered the remaining indexed label, `h12-metrics`. Section hints remain disabled in the locked policy. Bibliography filtering removed 44 passages from ordinary search across both sets without removing any registered gold passage. Some detached author-year entries still rank highly, including `h02-methods` and `h02-limitations`. The policy deliberately preserves ambiguous regions.

| Research field | Indexed / labels | Top 10 | Observed failure example |
| --- | ---: | ---: | --- |
| Problem | 16/17 | 13/17 | `h04-problem` ranks BERT's score paragraph ahead of the motivation on the same page. |
| Methods | 17/17 | 11/17 | `h02-methods` ranks a word-sense disambiguation reference above the description of where ELMo's representations come from. |
| Datasets | 14/15 | 7/15 | `h06-datasets` ranks a French translation example ahead of the span giving the translation directions. |
| Metrics | 14/17 | 4/17 | `h03-metrics` ranks a cross-entropy passage ahead of the Mult-Adds efficiency evidence. |
| Findings | 17/17 | 10/17 | `h02-findings` ranks a detailed results table ahead of the frozen label for the broader downstream improvement claim. |
| Limitations | 16/17 | 6/17 | `p2-limitations` ranks the survey introduction ahead of its specific classifier overhead discussion. |

Full rankings and per-field counts are in the [12-paper report](../../../evaluation/results/hybrid-retrieval-holdout.json) and [pilot report](../../../evaluation/results/hybrid-retrieval-pilot.json). Only public paper titles and stored source abstracts were available to the diagnostic field query builder, alongside the field name. The original answer-specific queries appear solely in a separate legacy reference column. Every candidate came from committed source-checked passages and could contribute at most one hit per label.

| Resource | 12-paper diagnostic | Five-paper pilot |
| --- | ---: | ---: |
| Selected retrieval latency, p50 / p95 | 139 / 195 ms | 132 / 185 ms |
| Unique candidates, p50 / p95 | 143 / 205 | 180 / 293 |
| FTS5 setup wall / CPU | 0.41 / 1.33 s | 0.19 / 0.72 s |
| SQLite space added | 1.50 MiB | 0.87 MiB |
| Peak process memory, including BGE and all ablations | 678 MiB | 660 MiB |
| Entire evaluation wall / CPU | 43.01 / 161.38 s | 18.89 / 67.08 s |

The runs used four CPU threads, a warmed pinned model, and existing Chroma indexes. FTS5 setup was timed separately. Query latency covers candidate generation and ranking, with warm vectors and lexical tables. Memory and total CPU include more work than the locked field retrieval, including ablations, scoring and citation validation. They exclude document parsing, vector rebuild, and any model inference for extraction.

## Hybrid reproduction

Run from the repository root using the disposable indexed copies created for the [retrieval audit](retrieval-audit.md). The diagnostic runner recognizes only the two inspected dataset hashes.

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
$env:HF_HUB_CACHE = (Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:RG_TEST_PINNED_BGE = '1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
Copy-Item .local/retrieval-rank-audit/holdout/audit.sqlite .local/retrieval-rank-audit/holdout/hybrid-replay.sqlite
.local/engine2-venv/Scripts/python.exe -m research_gap.hybrid_evaluation --dataset evaluation/datasets/adaptive-holdout-v1.json --database .local/retrieval-rank-audit/holdout/hybrid-replay.sqlite --vectors .local/retrieval-rank-audit/holdout/chroma --output .local/hybrid-holdout-replay.json
Copy-Item .local/retrieval-rank-audit/pilot/audit.sqlite .local/retrieval-rank-audit/pilot/hybrid-replay.sqlite
.local/engine2-venv/Scripts/python.exe -m research_gap.hybrid_evaluation --dataset evaluation/datasets/early-exit-adaptive-v1.json --database .local/retrieval-rank-audit/pilot/hybrid-replay.sqlite --vectors .local/retrieval-rank-audit/pilot/chroma --output .local/hybrid-pilot-replay.json
```

All 86 offline tests passed, including the opt-in pinned BGE checks. The additive migration was exercised with SQLite fixtures and legacy dense-only diagnostic copies. The worker resumes old jobs under their original dense configuration and reuses ranked passage checkpoints on hybrid retries. The bounded review port can return bibliography passages in an explicitly requested source window and rejects cursor and scope mismatches. The configured deadline is checked between stages and within SQLite operations. The current local BGE and Chroma calls have bounded input sizes and may overrun the soft deadline after dispatch.

- [ ] Tested commit/revision, commands, and pass/fail counts recorded here.
- [ ] `PassageRetriever` port reviewed and signed off by Engine 2 and Engine 5 owners.
- [ ] `chromadb` dependency addition in `pyproject.toml` reviewed before merge.
- [ ] Limitations and local-model check results documented separately from the offline suite.

Round A compared six frozen field queries on each of five papers without inference calls. Reference hits across the returned top-ten results fell from 34 to 24. Frozen evidence hits at ten stayed at 11 of 30. The pruning findings rank moved from 7 to 9. The detailed report records every field and remaining reference hit. [Before and after results](../../../evaluation/results/engine2-round-a-retrieval.json)

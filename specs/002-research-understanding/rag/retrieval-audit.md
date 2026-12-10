# Engine 2 retrieval root-cause audit

The dense retriever reproduces the previous 12-paper result of 19/70 at Recall@10. Chroma and exhaustive cosine search agree on the first labeled evidence rank for all 100 queries across the two inspected datasets. The largest gaps are getting specific enough queries and ordering the resulting candidates. The 12-paper result is diagnostic and the five-paper pilot is a development comparison.

## Configuration and isolation

- The actual CPU encoder loaded the local snapshot of `BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` and returned 384 dimensions. The maximum difference from unit norm was `1.20e-7`. Chroma 1.5.9 used cosine distance. Stored-vector dot products agreed with Chroma distances to within `7.16e-7`, and production results were ordered by ascending distance, expressed as descending `1 - distance`. Production and explicitly scoped Chroma top-10 results agreed on all queries. This comparison leaves the current HNSW settings in place.
- The production query path uses the passage encoder with an empty prompt. The [pinned BGE model card](https://huggingface.co/BAAI/bge-small-en-v1.5/blob/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/README.md) recommends `Represent this sentence for searching relevant passages: ` for short retrieval queries and leaves passages unprefixed. The diagnostic prefix arm changes the query only.
- Ready index selection checks session, job, optional corpus, and the exact study/document/version tuple. Chroma filters scope and document before results are limited. Returned vector metadata and committed SQLite passages are checked again. All 102 mismatched-scope controls returned `no_index`. Exclusion controls passed. All 26,195 candidate citation checks resolved to exact source offsets across 4,522 distinct indexed passages. The checks establish citation identity and text fidelity. Benchmark matching uses the frozen manually verified evidence spans to assess retrieval.

## Actual candidate recall

| Dataset | Labeled evidence indexed | Recall@5 | Recall@10 | Recall@20 | Recall@50 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 12-paper diagnostic, all questions | 67/70 | 16/70 | 19/70 | 34/70 | 51/70 | .123 |
| 12-paper diagnostic, indexed evidence | 67/67 | 16/67 | 19/67 | 34/67 | 51/67 | .129 |
| Five-paper pilot, all questions | 27/30 | 9/30 | 15/30 | 19/30 | 23/30 | .222 |
| Five-paper pilot, indexed evidence | 27/27 | 9/27 | 15/27 | 19/27 | 23/27 | .247 |

The 12-paper set has 48 top-10 misses with indexed evidence. Of those, 15 first appear at ranks 11–20, 17 at 21–50, and 16 beyond 50, as low as rank 153. The pilot has 12 indexed misses, split evenly across those bands, with a low of rank 180. Each row in the [12-paper rank data](../../../evaluation/results/retrieval-audit-holdout.json) and [five-paper rank data](../../../evaluation/results/retrieval-audit-pilot.json) identifies the paper version, field, first labeled evidence rank, and top rival. The six unavailable labels have no indexed evidence and no retrieval rank. Full-rank searches were limited to the paper’s actual passage count. Each benchmark question receives one hit at most, even if overlapping passages both match. A separate same-source span overlap check at 50% of the shorter span left the dense and tested fusion recall counts unchanged.

## What outranked the evidence

| Question | First evidence rank | Higher-ranked rival |
| --- | ---: | --- |
| Adam gradient statistics (`h01-methods`) | 12 | The top passage previews the algorithm and bias-correction sections. The labeled abstract span actually names lower-order moments. |
| BERT benchmark associated with 80.5% (`h04-datasets`) | 18 | A GLUE bibliography entry ranks first. It names the benchmark and omits the result. |
| Transformer German translation evaluation scale (`h05-metrics`) | 21 | The top result discusses BLEU and translation, but the example concerns English-to-French. |
| ELMo breadth of downstream improvements (`h02-findings`) | 153 | The top passage gives a genuine improvement on one downstream task. The frozen label asks for the broader claim in the abstract. |
| Transformer German benchmark (`h05-datasets`) | 11 | The top result names WMT 2014 English-to-German and appears relevant. It lies outside the frozen labeled span, so the benchmark records a miss. Independent alternative-span review would help measure label coverage. |

These cases distinguish references and neighboring topics from evidence that answers the specific question. The current section proxy was conservative. It found a same-page heading cue for only 118/2,927 diagnostic passages and 24/1,595 pilot passages. Across the 68 diagnostic gold-matching chunks, 67 had unknown sections; all 27 pilot gold-matching chunks had unknown sections. Section filtering would lose valid evidence. The weak section ablation establishes the limits of this proxy. It leaves improved section attribution open for a separate experiment.

## Diagnostic ablations

Benchmark questions already contain the reviewer’s topic clues. Arms using their text measure how current passages respond to more specific queries. Template arms use only the field and public paper title. The two input types must be compared separately when making production decisions.

| Arm | Diagnostic Recall@10 | Pilot Recall@10 | Diagnostic MRR@10 | Pilot MRR@10 |
| --- | ---: | ---: | ---: | ---: |
| Current generic field queries, dense | 0/70 | 2/30 | .000 | .021 |
| Generic field query plus title, dense | 29/70 | 4/30 | .138 | .029 |
| Concrete field template plus title, dense | 28/70 | 5/30 | .106 | .034 |
| Concrete field template plus title, BM25 | 26/70 | 1/30 | .093 | .005 |
| Concrete template plus title, dense and BM25 RRF | 31/70 | 3/30 | .137 | .019 |
| Concrete template plus title, prefixed dense and BM25 RRF | 27/70 | 1/30 | .149 | .007 |
| Benchmark question, dense | 19/70 | 15/30 | .123 | .222 |
| Benchmark question, dense with BGE instruction | 25/70 | 13/30 | .155 | .223 |
| Benchmark question, BM25 only | 42/70 | 18/30 | .268 | .321 |
| Benchmark question, section-preferred candidates only | 1/70 | 0/30 | .014 | .000 |
| Benchmark question, dense and sections RRF | 19/70 | 15/30 | .114 | .215 |
| Benchmark question, dense and BM25 RRF | 36/70 | 19/30 | .213 | .318 |
| Benchmark question, prefixed dense and BM25 RRF | 39/70 | 17/30 | .221 | .322 |
| Benchmark question, dense, BM25 and sections RRF | 35/70 | 19/30 | .209 | .307 |

The lexical trial used SQLite 3.45.1 FTS5 with `porter unicode61` and an OR query over up to 24 distinct terms. Each table contained one paper’s committed quotes. Fusion used the top 50 per branch and RRF constant 60. No extraction rule, production query, production index, or model weight changed for these trials.

The BGE instruction helps the specific diagnostic questions and lowers top-10 recall on the corresponding pilot. BM25 is the strongest diagnostic top-10 arm with benchmark questions. Equal-weight RRF improves the deep pool, while its top-10 result trails BM25 on the 12-paper set. With benchmark questions, the dense and lexical union contains 63/70 and 27/30 labels. With concrete field templates and public titles, the union holds 57/70 and 22/30, and the first 20 fused candidates hold 39/70 and 8/30. The field-template union ceilings fall short of the 85% end-to-end goal on both sets. This makes candidate generation the first implementation priority. Section hints and RRF should stay switchable in ablations.

No cross-encoder was run. The pool counts bound the performance of any reranker restricted to those candidates. Resource usage and latency budgets for the proposed hybrid path will need measurement through the production entry point after implementation.

## Reproduction

The audit used existing SQLite snapshots of the reviewed source artifacts, copied to disposable working databases. It rebuilt vectors with the current local adapter and used exact dot products for dense ablations alongside actual Chroma cutoff queries. The local commands were run with `PYTHONPATH` pointed at `src`, both Hugging Face offline flags enabled, and the existing local model cache selected.

```powershell
.local/engine2-venv/Scripts/python.exe .local/retrieval-audit-build.py
.local/engine2-venv/Scripts/python.exe .local/retrieval-rank-audit.py holdout evaluation/datasets/adaptive-holdout-v1.json evaluation/results/retrieval-audit-holdout.json
.local/engine2-venv/Scripts/python.exe .local/retrieval-rank-audit.py pilot evaluation/datasets/early-exit-adaptive-v1.json evaluation/results/retrieval-audit-pilot.json
```

The offline regression run passed 79 tests and skipped the three opt-in BGE checks. The initial attempt with only the Engine 2 environment could not import two API test modules. Adding the repository’s existing FastAPI dependency directory resolved both imports. All three opt-in BGE checks passed in a separate run.

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
$env:RG_TEST_PINNED_BGE = '1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -p test_token_chunking.py -v
```

The [hybrid retrieval proposal](hybrid-retrieval-plan.md) defines the implementation sequence and fresh validation protocol.

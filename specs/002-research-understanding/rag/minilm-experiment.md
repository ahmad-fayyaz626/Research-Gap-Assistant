# MiniLM reranking experiment

The default Engine 2 worker retains the [locked hybrid policy](../../../evaluation/datasets/hybrid-retrieval-policy-v1-lock.json). The optional analyst ranks a prefix of the same deduplicated candidates. It uses the field question and the paper title already available at runtime. The diagnostic labels are used only to score the result. The fresh 18-study cohort was kept outside the experiment.

## Snapshot and execution

The canonical Hugging Face ID for the approved model is `cross-encoder/ms-marco-MiniLM-L6-v2`. The downloaded revision is `233902d25c440f23af6f7d6e94d2946bac0bee0a`. The 90,870,598-byte safetensors file has SHA-256 `821d1aa69520101d6e0737f78a042ae25b19e5cb9160701909d10434f4aeb0ae`. The workspace cache contains the weights, configuration, and tokenizer files. Sentence Transformers 5.7.0 loads them locally on CPU without remote code. [Hugging Face model](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2)

The actual tokenizer checks each complete query–passage pair with its special tokens against the model's 512-token limit. Prediction explicitly disables truncation. The real CPU smoke test ranked Mars above an unrelated passage. A synthetic 608-token pair returned the token-limit diagnostic before inference. A slow batch, overlong pair, invalid score, or unavailable model makes the field retain its entire baseline ranking. A native CPU batch can finish after its dispatch deadline. Its scores are discarded on expiry.

The optional analyst configuration is part of the analysis checkpoint identity. The field checkpoint stores the returned passage IDs and any fallback reason before extraction. On replay it reads the stored order rather than scoring again. Existing baseline jobs retain their original configuration.

## Method

The diagnostic runner checks both dataset hashes and the locked baseline code and report hashes. It regenerates candidates with the locked BGE/FTS5 path and verifies that every baseline evidence rank through ten reproduces the accepted result. It tests prefixes of 20, 50, and 100 distinct candidates. Scored candidates may move within the prefix. The rest of the order is retained.

The primary sweep uses batch size eight and four CPU threads. It reuses complete batch scores at each prefix boundary. To compare 250 ms, one-second, and five-second budgets, it replays the measured batch boundaries and uses the complete baseline order whenever a batch crosses the deadline. Reported latency for a fallback includes the in-flight batch that crossed the limit. This is a timing replay, so it can differ from a fresh run under a different CPU load. A matched set of six queries per dataset, one per field, separately compares batches of 4, 8, and 16 at depth 50.

The baseline-only and reranking runs use separate processes for memory measurement. Latency includes warm hybrid candidate generation and ranking. Peak working set includes both local models when reranking is enabled. Model warm-up is reported separately.

## Results

**Keep the locked hybrid policy as the default.** Across the 100 diagnostic labels, the original candidate union contains 94 indexed labels. The ordered prefixes contain 62, 84, and 90 labels at depths 20, 50, and 100. The largest observed scoring pair was 439 tokens. All recorded fallbacks were due to time limits.

| Candidates | Reranking budget | Recall@5 | Recall@10 | MRR@10 | Gained / lost at 10 | Fallbacks | End-to-end p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Locked baseline | — | 40% | 51% | .272 | — | — | 145 / 220 ms |
| 20 | 250 ms | 40% | 51% | .272 | 0 / 0 | 100 | 773 / 1395 ms |
| 20 | 1 s | 40% | 51% | .267 | 0 / 0 | 88 | 1319 / 1949 ms |
| 20 | 5 s | 26% | 49% | .193 | 7 / 9 | 0 | 1506 / 2430 ms |
| 50 | 250 ms | 40% | 51% | .272 | 0 / 0 | 100 | 773 / 1395 ms |
| 50 | 1 s | 40% | 52% | .268 | 1 / 0 | 92 | 1326 / 1949 ms |
| 50 | 5 s | 28% | 42% | .176 | 10 / 19 | 1 | 3577 / 4925 ms |
| 100 | 250 ms | 40% | 51% | .272 | 0 / 0 | 100 | 773 / 1395 ms |
| 100 | 1 s | 40% | 51% | .272 | 0 / 0 | 100 | 1326 / 1949 ms |
| 100 | 5 s | 39% | 48% | .262 | 1 / 4 | 83 | 5368 / 5833 ms |

With 20 candidates and five seconds, the 12-paper set went from 40 to 40 top-10 hits and the pilot from 11 to 9. At depth 50 and one second, eight queries completed and one new label reached the top ten. That arm took approximately nine times the baseline median latency and reduced MRR.

| Dataset | Baseline peak RAM | Reranking sweep peak RAM | Baseline wall / CPU | Reranking sweep wall / CPU |
| --- | ---: | ---: | ---: | ---: |
| 12-paper diagnostic | 656 MiB | 929 MiB | 28.50 / 60.42 s | 514.61 / 1969.92 s |
| Five-paper pilot | 651 MiB | 911 MiB | 23.47 / 35.34 s | 258.21 / 954.27 s |

The matched 12-query batch probe at depth 50 measured median reranking times of 2.85, 3.42, and 4.02 seconds for batch sizes 4, 8, and 16 respectively. Four was fastest on this CPU for the measured subset. The main ranking sweep used batch size eight throughout.

| Field | Labels | Baseline Recall@5 / Recall@10 / MRR@10 | MiniLM depth 20, 5 s |
| --- | ---: | --- | --- |
| Problem | 17 | 12 / 13 / .441 | 8 / 12 / .328 |
| Methods | 17 | 11 / 11 / .473 | 10 / 12 / .334 |
| Datasets | 15 | 4 / 7 / .163 | 3 / 6 / .147 |
| Metrics | 17 | 2 / 4 / .097 | 1 / 4 / .044 |
| Findings | 17 | 8 / 10 / .332 | 4 / 10 / .259 |
| Limitations | 17 | 3 / 6 / .112 | 0 / 5 / .040 |

The per-field table gives hit counts for Recall@5 and Recall@10. The [12-paper report](../../../evaluation/results/minilm-holdout-reranking.json) and [pilot report](../../../evaluation/results/minilm-pilot-reranking.json) give every field result, original rank, reranked rank, fallback, and timing. Peak memory for the model-free control comes from the [12-paper baseline run](../../../evaluation/results/minilm-holdout-baseline.json) and [pilot baseline run](../../../evaluation/results/minilm-pilot-baseline.json).

## Reading the rank changes

The 12-paper set illustrates the trade-offs at depth 20 with a five-second budget. The Transformer German translation metric (`h05-metrics`) moved into the top 10 at rank 6, and Adam's stated scope (`h01-limitations`) moved into the top 10 at rank 7. BERT's question-answering metric (`h04-metrics`) moved from rank 1 to rank 7 when general model-description text was promoted. The variational autoencoder assumptions (`h07-limitations`) fell out of the top 10 as a title-only passage moved to rank 1. Some evidence reaches the first ten after MiniLM scoring, while exact metrics and qualifications can lose priority to a close match on the title.

The focused comparison reranked the same 20 candidates using batch size four and a five-second budget for both query formulations. Removing the title improved early ranks relative to the field-plus-title run. It still returned 9/34 top-10 hits at MRR .087, compared with 10/34 and .104 for the locked baseline. The field-plus-title query also returned 9/34, at MRR .042. Field-only metrics recovered 4/17 labels in the first ten and 3/17 in the first five. Field-only limitations recovered 5/17 in the first ten and 3/17 in the first five. All pairs in this comparison completed within the configured budget. [12-paper title comparison](../../../evaluation/results/minilm-holdout-focus.json) · [Pilot title comparison](../../../evaluation/results/minilm-pilot-focus.json)

The direct adapter probes used metrics and limitations on one paper from each dataset. The four 250 ms trials and four one-second trials all preserved the original order after timeout. The longest reranking stage in those groups ran for 0.93 and 1.65 seconds respectively before the in-flight batch returned. All four five-second trials completed. The timeout constrains batch dispatch and result acceptance, with no hard cancellation of an active CPU call. [Deadline probes](../../../evaluation/results/minilm-deadline-probes.json)

## Reproduce

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
$env:HF_HUB_CACHE = (Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:RG_TEST_PINNED_BGE = '1'
$env:RG_TEST_PINNED_MINILM = '1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
```

All 90 tests passed with both pinned-model checks enabled. The tests cover a real overlong pair, late-batch fallback, paper/version rejection, preservation of citation passages, and reuse of the checkpointed experiment order.

Use the disposable SQLite copies and Chroma directories from the hybrid diagnostics:

```powershell
.local/engine2-venv/Scripts/python.exe -m research_gap.reranking_evaluation --dataset evaluation/datasets/adaptive-holdout-v1.json --database .local/retrieval-rank-audit/holdout/hybrid-selected.sqlite --vectors .local/retrieval-rank-audit/holdout/chroma --output .local/minilm-holdout.json
.local/engine2-venv/Scripts/python.exe -m research_gap.reranking_evaluation --dataset evaluation/datasets/early-exit-adaptive-v1.json --database .local/retrieval-rank-audit/pilot/hybrid-selected.sqlite --vectors .local/retrieval-rank-audit/pilot/chroma --output .local/minilm-pilot.json
```

Add `--baseline-only` and choose a new output file for a separate baseline measurement. Use `--focus-titles` with a new output path to replay the metrics and limitations query comparison. Use `start_reranking_analyst` from the normal analysis worker slot for an explicit opt-in run.

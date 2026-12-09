# Controlled Evaluation — implementation plan

**Status:** Proposed for team review. Implementation has not started.

## Delivery boundary

Milestone 9 builds the benchmark harness around [evaluation/](../../../evaluation/datasets/README.md) without altering the production engines' decision rules. Frozen adapters implement the exact same `Provider` and `AcquisitionService` protocols used in production so `fixed_sequential` and `adaptive_agentic` share identical storage, citation checks, and budget tracking. Live operational demos remain separate from `evaluation/results/`.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | `csv`/`json` exports, deterministic blinding seeds, `statistics`, `subprocess` git SHA capture, and `urllib`/socket test guards. |
| Pydantic | Validate `EvaluationSuite`, `EvaluationConfig`, `SystemRunArtifact`, `MetricSummary`, and `BlindReviewPacket`. |
| Production engines (`src/research_gap/`) | Reuse `Discovery`, `AcquisitionService`, `PassageRetriever`, Engine 2, Engine 3, Engine 4, Engine 5, and `BudgetLedger`. |
| `unittest` | Verify frozen isolation, matched-control parity, baseline execution, metric denominator accuracy, and blind export integrity. |

```text
src/research_gap/
  evaluation/
    __init__.py
    contracts.py                       EvaluationConfig, EvaluationSuite, SystemRunArtifact, MetricSummary, BlindReviewPacket
    frozen.py                          FrozenProviderAdapter & FrozenDocumentFetcher over frozen discoverable pools
    baselines.py                       basic_llm, standard_rag, fixed_sequential, and adaptive_agentic runners
    scorer.py                          automated citation resolution, fallback completeness, latency/token/cost aggregation
    runner.py                          pilot calibration, 4-system benchmark CLI, blind review export & unblinding joiner
evaluation/
  baselines/                           frozen baseline prompts & config snapshots
  datasets/                            edge-latency-v1.json + labeled real-paper evaluation suites
  results/                             pilot calibration logs, 4-system tables, blind scoring keys, final report
tests/evaluation/
  test_frozen.py                       zero-network guard, frozen provider pagination & PDF retrieval
  test_baselines.py                    matched-control invariant + all 4 systems running offline end-to-end
  test_scorer.py                       exact denominator checks, fallback completeness, uncertain preservation, blind keys
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `EvaluationConfig` | `suite_id`, `model_identity`, `temperature` (`0.0`), `embedding_model`, `embedding_revision`, `limits: GlobalLimits`, `pilot_mode: bool`, and `seed: int`. |
| `FrozenTopicCase` | `topic_id`, `session: ResearchSession`, `starting_corpus_ids`, `discoverable_pool_records`, `documents`, `labeled_extractions`, and `expected_verdicts`. |
| `SystemRunArtifact` | `system_name` (`basic_llm`, `standard_rag`, `fixed_sequential`, `adaptive_agentic`), `topic_id`, `config_hash`, `git_sha`, `final_corpus_id`, `gaps`, `decisions`, `usage`, and `status`. |
| `MetricSummary` | `system_name`, `topic_count`, `citation_resolution_rate`, `extraction_completeness`, `fallback_recovery_count`, `decision_accuracy`, `uncertain_rate`, `mean_latency_s`, `total_tokens`, and `estimated_cost`. |

## Execution and persistence

1. **Freeze datasets and human labels first.** Author labeled real-paper evaluation suites alongside `edge-latency-v1.json` in `evaluation/datasets/` using the rubric in [evaluation/datasets/README.md](../../../evaluation/datasets/README.md), freezing passage labels before inspecting system runs.
2. **Isolate network via `FrozenProviderAdapter` & `FrozenDocumentFetcher`.** Read discoverable candidate `Record`s, PDFs/pages, and abstracts strictly from the suite bundle, faithfully simulating provider pagination, rate limits, partial outages, and `metadata_only` records as configured by the fixture.
3. **Run matched baselines.** Execute all four systems against identical topic inputs and `EvaluationConfig`:
   - `basic_llm`: single model call with `session.idea`.
   - `standard_rag`: indexes `starting_corpus` with local ChromaDB, fetches top-`k` for `session.idea`, runs one synthesis call.
   - `fixed_sequential`: invokes Engines 1–5 with `allow_query_revision=False`, `allow_retrieval_fallback=False`, `allow_claim_refinement=False`, `allow_early_stopping=False`.
   - `adaptive_agentic`: invokes Engines 1–5 with all adaptive behaviors enabled under identical `GlobalLimits`.
4. **Calibrate pilot defaults.** Run pilot mode on a calibration subset first, write `evaluation/results/pilot-<date>.json` reporting p50/p95 tokens, cost, and latency, and update recommended defaults in [ARCHITECTURE.md](../../../ARCHITECTURE.md) if approved.
5. **Score, export blind review packets, and report.** Run `scorer.py`, generate randomized `BlindReviewPacket` sheets (`evaluation/results/blind-<suite>.json` + separate key), import completed team ratings, and emit the final 4-system summary with limitations.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Outbound non-localhost HTTP attempt in frozen mode | Abort run immediately with `EvaluationIsolationError` rather than silently contaminating benchmark data with live search results. |
| Mismatched configs between `fixed_sequential` and `adaptive_agentic` | Refuse comparative summary generation (`ControlMismatchError`) unless model, embedder, starting corpus, pool, and limits match. |
| System run crashes or times out on one topic | Record failed/incomplete `SystemRunArtifact` (`status="failed"`, `uncertain` gaps) and include it in full metric denominators. |

Keep live operational runs completely outside `evaluation/results/` benchmark summaries.

## Testing and verification

Verify frozen pool execution across all 4 baseline runners with network blocked, verify matched-control validation catches mismatched model/limit configs, and verify `scorer.py` preserves `uncertain` and failed counts in every denominator.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/evaluation -v
```

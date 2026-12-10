# P4 — Controlled Evaluation & Baselines

**Status:** Proposed for team review.

## Start here

This module implements Milestone 9's controlled experiment comparing four systems—**Basic LLM**, **Standard RAG**, **Fixed Sequential Workflow**, and **Adaptive Agentic Workflow**—under matched models, tools, starting corpora, frozen discoverable pools, and resource ceilings. It also calibrates pilot resource budgets, aggregates independent team rubric ratings, and exports reproducible results into `evaluation/results/`. It never hits live literature APIs during benchmark runs.

1. [Milestone 1](../../000-research-foundation/spec.md) provides the frozen `FrozenExample` schema and [review rubric](../../../evaluation/datasets/README.md).
2. [Milestones 7–8](../../005-evidence-verification/spec.md) deliver the full adaptive pipeline and dashboard.
3. Milestone 9 runs matched pilot and final benchmarks across all four systems. Start with the [task list](tasks.md) and follow the [plan](plan.md) for frozen adapters, baseline isolation, pilot calibration, and metric scoring.

**Outcome.** Produce an objective, reproducible comparison testing whether adaptive agentic decisions (query revision, retrieval broadening fallback, claim refinement, and early-stopping critic search) improve research-gap quality and decision accuracy over non-adaptive baselines at a comparable resource budget, reporting wins, `uncertain` outcomes, costs, and limitations honestly.

## Scope and boundaries

This package delivers Milestone 9 in the [roadmap](../../../ROADMAP.md). Follow [ARCHITECTURE.md](../../../ARCHITECTURE.md) for matched experimental controls, frozen pool isolation, pilot budget calibration, human rubric labeling, and strict separation from live discovery demonstrations.

| Boundary | Responsibility |
| --- | --- |
| Evaluation datasets → harness | Supply versioned frozen topic suites (starting corpus + wider discoverable pool containing counterexamples, abstract-only papers, unknown fields, and preprint pairs) and ground-truth passage labels. |
| Frozen adapters | Implement `FrozenProviderAdapter` and `FrozenDocumentFetcher` serving Engines 1–5 strictly from local frozen pools with zero outbound network access. |
| Four baseline runners | Execute `basic_llm`, `standard_rag`, `fixed_sequential`, and `adaptive_agentic` under identical configured LLM, local embedder revision, starting corpus, and resource budgets. |
| Scorer & blind review exporter | Measure structural/budget metrics automatically, export blinded outputs for independent team labeling, and compile final tables with full denominators and limitations in `evaluation/results/`. |

## Inputs and outputs

**Inputs.** Versioned benchmark datasets in `evaluation/datasets/`, `EvaluationConfig` (model identity/temperature, pinned local embedder revision, calibrated `GlobalLimits`, baseline modes), and completed blind team rubric files.

**Outputs.** Persist under `evaluation/baselines/` and `evaluation/results/`:

- Reproducible baseline configuration snapshots and per-topic frozen execution traces (`SystemRunArtifact`).
- Automated metrics per system: citation span resolution rate, schema validity rate, study-count cap compliance, `attempted` vs `analyzed` counts, latency (`elapsed_seconds`), `provider_calls`, `model_calls`, `model_tokens`, and `estimated_cost`.
- Aggregated human-review rubric metrics (retrieval relevance, extraction completeness/correctness including fallback recoveries, citation claim support, counterevidence detection, decision correctness, gap usefulness, and `uncertain` rate) with explicit denominators and reviewer limitations.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| EX-01 | Enforce identical experimental controls across compared systems (especially `fixed_sequential` vs `adaptive_agentic`): hold constant the LLM identity/temperature, available tool definitions, starting corpus, frozen searchable discoverable pool, English evaluation scope, and global study/call/token/time/cost ceilings. |
| EX-02 | Implement all four required baselines behind one runner interface: (1) `basic_llm` (idea only, zero retrieval/tools), (2) `standard_rag` (single-pass vector retrieval over the starting corpus + single-shot synthesis), (3) `fixed_sequential` (Engines 1–5 once with deterministic/single-shot queries, no query revision, no retrieval broadening fallback, no claim refinement, and no dynamic early stopping), and (4) `adaptive_agentic` (full adaptive Engines 1–5). |
| EX-03 | Route all discovery searches, critic searches, and document acquisitions through deterministic frozen-pool adapters during experimental evaluation. Actively guard/block external HTTP calls to OpenAlex, Semantic Scholar, arXiv, or remote PDFs during benchmark execution. |
| EX-04 | Run a **pilot calibration** pass over representative pilot topics prior to the final evaluation run to establish realistic monetary, token, and elapsed-time defaults in `GlobalLimits`. Record pilot measurements and chosen operating defaults explicitly. |
| EX-05 | Compute automated metrics (exact citation resolution to `PaperVersion`/`page`/offsets, extraction completeness on labeled facts missed by initial retrieval, `retain`/`refine`/`reject`/`uncertain` counts, latency, calls, tokens, estimated cost) and support exporting anonymized/blinded packets so team members can score outputs independently before unblinding. |
| EX-06 | Report every denominator, `uncertain` verdict, partial run, failed extraction/search, and reviewer limitation honestly in `evaluation/results/`. Never omit failed or `uncertain` topics from average quality or latency calculations. |
| EX-07 | Tag every exported result artifact with dataset ID/hash, git commit SHA, `EvaluationConfig` hash, model identity, embedder revision, and run timestamp for repeatability. Keep live-provider demonstration logs in separate non-benchmark records. |

## Acceptance criteria

Exercise these cases offline with `edge-latency-v1`, a multi-topic frozen evaluation suite, stubbed and real local/configured models, and a network-blocking guard.

| Case | Observable result |
| --- | --- |
| Frozen isolation (`EX-03`) | Running all four baselines raises an error immediately if any code path attempts an external HTTP connection outside localhost/configured inference; all four produce complete `SystemRunArtifact`s offline. |
| Matched controls (`EX-01`, `EX-02`) | Comparing `fixed_sequential` and `adaptive_agentic` metadata confirms identical `model_identity`, `embedding_revision`, `starting_corpus_id`, `discoverable_pool_id`, and `GlobalLimits`, while adaptive trace shows query revision / fallback / refinement flags toggled. |
| Pilot calibration & defaults (`EX-04`) | Pilot runner measures latency/token/cost quantiles on pilot cases and writes a calibration summary justifying `GlobalLimits` defaults before final evaluation. |
| Complete metrics & blind export (`EX-05`, `EX-06`, `EX-07`) | Automated scorer reports citation resolution, extraction completeness (including fallback delta), `uncertain` rates, latency, tokens, and cost across full denominators; blind export omits system names (`basic_llm`/`adaptive_agentic`) until unblinding. |

## Proposed defaults

1. **Pilot before benchmark.** Always run pilot calibration on a small representative subset before freezing `GlobalLimits` for the main 4-system run.
2. **Blinded evaluation.** Export team review packets with randomized system aliases (`System-A..D`) mapped via a separate key file to reduce reviewer bias.
3. **Full denominators.** Report both conditional scores (when a citation exists) and unconditional scores over all topics/gaps including `uncertain` and failed cases.

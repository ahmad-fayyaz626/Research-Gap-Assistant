# Engine 5 — Evidence Verification implementation plan

**Status:** Not started. Read the [decision-first amendment](spec.md#decision-first-amendment-approved-2026-12-12) first.

## Building on the fast path

Reuse these existing functions instead of writing new pipeline code:

| Need | Existing code |
| --- | --- |
| Load the candidates | Replay `run_fast_path` (zero calls), or read `StrategyStore(repo, "gap_discovery", …)` document `@gaps` |
| Search providers | `discovery/providers.py` adapters and the `discovery/workflow.py` journal (provider budget, spacing, RD-12 lookup) |
| Screen new abstracts | `understanding/preliminary.run_preliminary_profiles(..., sentence_references=True)`, extended to accept an explicit study list |
| Acquire new studies | New `AcquisitionService` entry point for critic studies that calls `repository.admit(..., limit=45)` (see the spec's implementer facts) |
| Index | `rag/store.PassageIndex.index` |
| Check a claim in full text | `gaps/decide.run_checks` with the runner's `investigate` (Engine 2 on-demand reader), at least 2 calls per check |
| Rebuild matrix and graph | `ComparisonEngine.run(repo, corpus_id, index_config_key)` and `load_comparison_input` |
| Reserved, replayable model calls | `gaps/reasoner.structured_call` with a new strategy name (for example `verification`) |

The ledger, replay and pacing guarantees then come for free. A `verification_*` table is only needed if `Decision` chains cannot be stored as strategy plans. Any new table is a shared SQLite migration, so test it on a fresh database and on a copy of a live database.

## Delivery boundary

Engine 5 closes the research loop by challenging [Engine 4's candidates](../004-gap-discovery/spec.md) through the shared [Engine 1](../001-research-discovery/spec.md) provider contract, [Milestone 4](../002-research-understanding/document-processing/spec.md) acquisition/RAG pipeline, [Engine 2](../002-research-understanding/spec.md) paper extraction, and [Engine 3](../003-research-comparison/spec.md) matrix/graph updates. Keep all existing Milestone 1–6 entry points intact and test Engine 5 offline using frozen discoverable pools and mocked `CriticModel` responses before live integration.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | Round scheduling, study-ID deduplication against SQLite attempts, `sqlite3` transactions, and test clocks. |
| Pydantic | Enforce `CandidateRevision` lineage and `Decision` evidence/disjointness invariants from `contracts.py`. |
| LangGraph | Route `assess_corpus -> plan_critic_queries -> search -> ingest_and_extract -> advance_corpus -> finish` inside the worker. |
| Discovery & Milestone 4/2/3 services | Reuse `Provider` adapters (or `FrozenProviderAdapter`), `AcquisitionService`, `PassageRetriever`, Engine 2 extractor, and Engine 3 builder. |
| Replaceable LLM interface | Schema-validated `CriticModel` for balanced query planning, evidence reconciliation, and structured claim verdicts. |
| `unittest` | Run outcome, refinement-recheck, cross-candidate update, global-cap, outage, and interruption-replay tests. |

```text
src/research_gap/
  verification/
    __init__.py
    contracts.py                       VerificationLimits, CriticQueryPlan, RoundOutcome, CriticVerdict, VerificationResult
    critic.py                          CriticModel protocol, structured verdict/query schemas, prompt & fallback policy
    reconciler.py                      corpus snapshot advancement, Engine 3 rebuild hook, all-candidate reassessment
    repository.py                      SQLite tables for rounds, critic_attempts, revisions, decisions, and replay
    workflow.py                        LangGraph 2-round verification loop, early stop, and 10/45 study-cap guards
tests/verification/
  fixtures/                            multi-gap seeded pools, edge-latency-v1 extended pool, outage & refine fixtures
  test_contracts.py                    Decision disjointness, corpus-inclusion, and refinement lineage checks
  test_critic.py                       dual-sided query generation, structured verdicts, untrusted passage isolation
  test_reconciler.py                   corpus advancement, cross-candidate verdict flips, refinement recheck rule
  test_workflow.py                     2-round/10-per-round/45-cap enforcement, early stopping, outages, crash replay
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `VerificationLimits` | `max_rounds` (`2`), `max_new_studies_per_round` (`10`), `max_total_studies` (`45`), `max_provider_calls`, `max_model_calls`, `max_model_tokens`, and `max_seconds`. |
| `CriticQueryPlan` | `round_number`, `gap_id`, `revision_id`, `supporting_queries: tuple[Query, ...]`, and `counter_queries: tuple[Query, ...]`. Requires at least one counter query unless budget prevents dispatch. |
| `CriticVerdict` | Proposed `outcome` (`retain`, `refine`, `reject`, `uncertain`), `supporting_ids`, `conflicting_ids`, `reason`, and optional narrowed `refined_claim`/`refined_question` when `outcome == "refine"`. |
| `RoundOutcome` | `round_number`, `queries_dispatched`, `coverage: dict[Source, Coverage]`, `new_studies_attempted`, `new_studies_analyzed`, `corpus_id_before`, `corpus_id_after`, and `early_stopped_gaps`. |
| `VerificationResult` | `session_id`, `job_id`, `final_corpus_id`, `revisions`, `decisions`, `rounds`, `model`, `model_calls`, `model_tokens`, `provider_calls`, `unresolved_calls`, `elapsed_seconds`, and `estimated_cost`. |

## Execution and persistence

1. **Assess existing corpus first.** Load active `CandidateRevision`s and current `ComparisonSnapshot` (`corpus_id`). Evaluate each active candidate using `ComparisonSnapshot` and corpus-scoped `PassageRetriever` hits via `CriticModel` (reserving tokens in `critic_attempts` first). Record initial `Decision` rows if decisive evidence already exists in the starting corpus, marking resolved gaps early-stopped.
2. **Plan dual-sided queries for unresolved gaps.** If unresolved gaps remain and `round_number <= max_rounds` and remaining global budget (`45 - attempted_studies > 0`), ask `CriticModel` for balanced supporting and disconfirming `Query` pairs per active gap, preserving session `date_from`/`date_to`/`language`.
3. **Search and filter against prior job attempts.** Dispatch bounded provider/pool calls using the same rate-spacing and write-ahead reservation pattern as Engine 1. Deduplicate results by `study_id` (`doi`/`arxiv`/provider ID normalization) and drop any `study_id` already present in `study_attempts` for `job_id`. Select up to `min(max_new_studies_per_round, 45 - attempted_studies)` new unique studies fairly across unresolved gaps.
4. **Ingest via shared pipeline and advance corpus.** Run selected new studies through Milestone 4 (`AcquisitionService` + `RAG`) and Engine 2 (`PaperProfile` extraction). If at least one new `SourceDocument` was committed, mint the next `CorpusSnapshot` (`corpus_id`) and run Engine 3 to produce the updated `ComparisonSnapshot`.
5. **Reassess all candidates & process refinements.** Re-evaluate every gap (including previously `uncertain` or newly refined ones) against the updated `ComparisonSnapshot` and stored passages. When `outcome == "refine"`, save the `refine` `Decision` on `rev_k`, mint `rev_{k+1}` with `previous_revision_id=rev_k.id` and `corpus_id=current_corpus_id`, and queue `rev_{k+1}` for re-verification—never copying `rev_k`'s verdict onto `rev_{k+1}`. At completion, ensure every gap's latest revision has a committed `Decision` stamped with `final_corpus_id`.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Provider outage or partial failure in critic round | Record per-source coverage explicitly; proceed with available hits; leave unverified candidates `uncertain` with search-limitation reason. |
| `CriticModel` proposes invalid citation or overlapping IDs | Reject proposal via `Decision` validator, log diagnostic rejection, retry within budget or downgrade cleanly to `uncertain` keeping only verified passages. |
| `45`-study or `10`/round cap hit mid-batch | Stop admitting further new studies immediately, reconcile committed documents into `CorpusSnapshot`, reassess all candidates, and finalize remaining unresolved gaps as `uncertain`. |
| Worker crash mid-round or mid-reassessment | Reuse committed `critic_attempts`, `study_attempts`, `CorpusSnapshot`, `CandidateRevision`s, and `Decision`s from SQLite without re-fetching or duplicating counts. |

Treat all newly fetched abstracts, PDFs, and critic search results as untrusted input. Log only usage counts, coverage summaries, and redacted reasons; document that `CriticModel` receives candidate claims, comparison summaries, and verified passage quotes.

## Testing and verification

Use frozen discoverable pools (`edge-latency-v1` extended pool + a 5-gap multi-outcome pool), fake clocks, stubbed `CriticModel` responses, and SQLite interruption fixtures testing all 4 outcomes, refinement rechecks, cross-candidate flips, study caps, provider outages, and mid-round crashes.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/verification -v
```

# Engine 4 — Gap Discovery implementation plan

**Status:** Proposed for team review. Implementation has not started.

## Delivery boundary

Engine 4 bridges [Engine 3's comparison snapshot](../003-research-comparison/spec.md) to [Engine 5's verification loop](../005-evidence-verification/spec.md). Keep candidate generation deterministic around grounded signals from Engine 3 and corpus-scoped passage checks from [RAG](../002-research-understanding/rag/spec.md), reserving model calls in SQLite before dispatch. Offline tests substitute stubbed structured model outputs over frozen snapshots without live LLMs.

## Libraries and proposed layout

| Dependency | Use |
| --- | --- |
| Python standard library | Deterministic signal ranking, stable `gap_id`/`revision_id` generation, `json`, `sqlite3` transactions, and test clocks. |
| Pydantic | Validate `CandidateRevision` (reused from `src/research_gap/contracts.py`), `GapSignal`, `GapMetadata`, and `GapDiscoveryResult`. |
| NetworkX (via Engine 3) | Inspect graph structure (`REPORTS_LIMITATION`, coverage disparities backed by explicit nodes) cleanly. |
| Replaceable LLM interface | Schema-validated structured gap synthesis and support checking behind `GapReasoner` protocol. |
| `unittest` | Run signal-extraction, unknown-cell rejection, citation-support validation, 5-cap, fallback, and replay tests. |

```text
src/research_gap/
  gaps/
    __init__.py
    contracts.py                       GapSignal, GapMetadata, CandidateGapBundle, GapDiscoveryResult
    signals.py                         extract grounded limitation/missing-eval/conflict signals; block unknown-only signals
    reasoner.py                        GapReasoner protocol, structured model prompt/schema, deterministic signal fallback
    validator.py                       corpus scope check, unknown-cell check, claim-rationale support check, 5-candidate cap
    repository.py                      SQLite gap_runs, gap_candidates, and write-ahead gap_attempts tables
    engine.py                          orchestrates signal extraction -> optional RAG context -> reasoner -> validate -> commit
tests/gaps/
  fixtures/                            unknown-only snapshots, multi-signal snapshots, off-corpus citation scenarios
  test_contracts.py                    CandidateRevision and GapMetadata validation invariants
  test_signals.py                      limitation/conflict extraction and strict rejection of unreported/empty-cell gaps
  test_validator.py                    corpus scope, session isolation, irrelevant-quote rejection, 5-cap ordering
  test_reasoner.py                     structured schema validation, prompt-injection resilience, signal fallback
  test_gaps_engine.py                  end-to-end starting-v1 -> candidate generation, budget exhaustion, crash replay
```

## Data contracts

| Contract | Fields and invariants |
| --- | --- |
| `GapSignal` | `signal_id`, `kind` (`author_reported_limitation`, `missing_evaluation`, `conflicting_findings`), `attribution` (`author_reported`, `analyst_inference`), `summary`, `study_ids`, `evidence_ids` (`min_length=1`). |
| `GapMetadata` | `revision_id`, `gap_id`, `basis_kind`, `attribution`, `qualitative_strength` (`tentative`, `moderate`, `conflict_driven`), `scope_notes`, `examined_study_ids`, `signal_ids`, and `model_identity`. |
| `CandidateGapBundle` | Pairs `revision: CandidateRevision` (with `previous_revision_id=None`, non-empty `evidence_ids`, scoped `claim`/`rationale`/`question`) with `metadata: GapMetadata`. |
| `GapDiscoveryResult` | `session_id`, `job_id`, `corpus_id`, `candidates` (`max_length=5`), `rejected_proposals`, `status` (`complete`, `partial`, `empty`, `failed`), `model`, `model_calls`, `model_tokens`, `unresolved_calls`, `elapsed_seconds`, `estimated_cost`. |

## Execution and persistence

1. **Extract deterministic grounded signals.** Scan `ComparisonSnapshot` for (a) `REPORTS_LIMITATION` graph edges grouped by normalized limitation, (b) `ConflictPair`s, and (c) explicit coverage gaps where comparable studies with positive `supported` extractions on `method`/`dataset` contrast with explicit scope exclusions—explicitly excluding `unreported`, `insufficient_evidence`, and `unavailable` cells from generating any signal.
2. **Enrich with corpus-scoped RAG context (bounded).** When a signal benefits from broader context, call `PassageRetriever.retrieve(corpus_id=snapshot.corpus_id)` within a strict per-run lookup limit, verifying every returned passage belongs to `corpus_id`.
3. **Propose scoped candidates via `GapReasoner`.** Reserve model call + token budget in `gap_attempts` (write-ahead SQLite transaction) before calling the configured model. Supply the research `idea`, normalized signals, and quoted passage snippets wrapped as untrusted data. Request up to `5` structured proposals with `claim`, `rationale`, `question`, `attribution`, and cited `evidence_ids`. Settle actual token usage immediately after response.
4. **Validate and cap proposals.** Reject any proposal whose `evidence_ids` contain IDs absent from `corpus_id`, belong to another `session_id`, originate exclusively from unknown fields, or fail claim-rationale support validation (using the shared replaceable support checker). Sort surviving bundles deterministically (`conflict_driven` / multi-study `moderate` before single-study `tentative`, tie-breaking by stable signal ID) and cap at `5`.
5. **Commit atomically by `(job_id, corpus_id)`.** Store `gap_runs` and `gap_candidates` in one SQLite transaction. On restart, reuse committed candidates and settled `gap_attempts` without re-invoking the model or duplicating IDs.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Zero grounded signals in snapshot | Return `GapDiscoveryResult(candidates=(), status="empty")` without calling the reasoner LLM. |
| Model proposes ungrounded/off-corpus/injected gap | Reject proposal in `validator.py`, record safe reason in `rejected_proposals`, and preserve valid siblings. |
| Model unavailable or token budget exhausted | Retry within remaining budget; if unresolved and grounded signals exist, emit labelled `signal_fallback` candidates (`<= 5`), else `status="failed"`. |
| Worker interruption mid-call | Unsettled `gap_attempts` row stays visible (`unresolved_calls` tracked); bounded retry uses remaining budget or falls back cleanly. |

Treat retrieved passages and model JSON strictly as untrusted data. Never log raw private research ideas or passage bodies in routine logs; document that the configured model receives the research objective, normalized comparison signals, and selected verified passage quotes.

## Testing and verification

Use frozen snapshots from Engine 3 testing: an unknown-only matrix (must yield `0` candidates), `edge-latency-v1`'s `starting-v1` (must emit a scoped `author_reported` candidate), an 8-signal snapshot (must cap at `5`), off-corpus and unsupported citation injection cases, and crash replay mid-model-call.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests/gaps -v
```

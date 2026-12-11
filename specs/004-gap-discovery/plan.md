# Engine 4 — Gap Discovery implementation plan

**Status:** Implemented 2026-12-11 for the fast path, with the deviations below. The text after this list is the original plan.

**As built.**

- `gaps/signals.py` extracts the signals (GD-T02).
- `gaps/literature.py` holds the synthesis, the two validation steps, ranking, fallback and persistence (GD-T03 to GD-T05).
- `gaps/contracts.py` holds `GapSignal`, `GapMetadata`, `CandidateGapBundle` and `GapDiscoveryResult`. The shared `contracts.py` is unchanged; `CandidateRevision` is reused from it.
- `gaps/reasoner.py::structured_call` makes the reserved, replayable model calls.
- The runner calls `discover_gaps` after the verdict (DF-09).

**Deviations from the original plan.**

- **Persistence.** Calls and the committed result use the existing Engine 2 SQLite ledger (`StrategyStore`, strategy `gap_discovery`; result keyed by idea and snapshot). The planned `gap_runs`, `gap_candidates` and `gap_attempts` tables were not added. This avoids a shared schema migration and keeps the same write-ahead, budget and replay guarantees.
- **Step 2 (claim support).** Step 2 is one model call that judges every surviving proposal against its cited quotes. The Engine 2 clause checker was not reused, because rationales are short syntheses, not quotable claims.
- **Optional enrichment (step 2 of the plan).** Built as a bounded limitations read, not a free retrieval. Before the signals are extracted, `enrich_limitations` asks Engine 2's on-demand reader (corpus-scoped retrieval, claim and clause verification) one question, "the authors' stated limitations or future work", for screened studies that have indexed full text and no verified limitation yet. The counterexample study goes first, then the others by rank. It only spends calls above the 2 kept for synthesis and support, and needs at least 2 to start. If any read ran, the Engine 3 snapshot is rebuilt so that verified answers become signals. Reason: in live runs 6 and 7, abstracts alone gave at most 2 thin limitation signals.
- **Signal quotes.** A signal's quote is kept up to 1,500 characters (not 400). The support call also receives each signal's statement, evidence tier and study titles, and is told that a verified-tier statement counts as stated. Reason: in live run 7 the 400-character cut dropped the sentence that supported a correct proposal.
- **Call reserve (fast path).** The runner keeps 8 of its 18 Luna calls for this stage: 2 for synthesis and support and up to 6 for limitation reads (2–3 papers at 2–3 calls each). The decision's checks are capped at 6 and stop short of the reserve. Reason: live run 9's checks used 7 of 15 calls, so no paper could be read and no gap survived; run 8 had 8 calls and found 2 supported gaps. Luna averaged 12.5 s per call, so the worst case adds about 40 s against the old cap.
- **Missing-evaluation signals.** These come only from a study's own verified explicit-negative claim, corroborated by another study's evidence in the same field. Because the authors state the absence themselves, the signal is `author_reported` (the frozen `gap-v1` example).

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

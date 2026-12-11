# Engine 4 — Gap Discovery implementation plan

**Status:** Implemented 2026-12-11 on the decision-first fast path, with the call reserve added 2026-12-12. This plan describes the code as built. Where it departs from the original design, the reason is under *Deviations*.

## Delivery boundary

Engine 4 bridges [Engine 3's comparison snapshot](../003-research-comparison/spec.md) to [Engine 5's verification loop](../005-evidence-verification/spec.md). It has two parts, both in `src/research_gap/gaps/`:

1. **Decision** (DF-06, DF-07 in the [decision-first spec](../platform/decision-first/spec.md)): one verdict for the idea (*not novel*, *gap candidates* or *insufficient evidence*) with targeted full-text checks. See the [decision-first plan](../platform/decision-first/plan.md).
2. **Literature gaps** (GD-01 to GD-07, this spec): run after the verdict, whatever it is. It returns up to 5 grounded `CandidateRevision`s for Engine 5.

Model calls are reserved in SQLite before dispatch. Offline tests use stubbed structured model outputs over frozen snapshots.

## Files

| File | Contents |
| --- | --- |
| `gaps/contracts.py` | `GapSignal`, `GapProposalReply`, `GapSynthesisReply`, `GapSupportItem`, `GapSupportReply`, `GapMetadata`, `CandidateGapBundle`, `GapDiscoveryResult`; `MAX_GAPS = 5`; `SIGNAL_FALLBACK`. The shared `CandidateRevision` is reused unchanged. |
| `gaps/signals.py` | `extract_signals(snapshot, data)` (GD-T02). |
| `gaps/literature.py` | `enrich_limitations`, `discover_gaps`, `fallback_bundles`, the synthesis and support instructions, step-1 validation, strength, ranking and storage (GD-T03 to GD-T05). |
| `gaps/reasoner.py` | `structured_call`: reserved, replayable, bounded-retry model calls. |
| `gaps/validator.py` | `UNIVERSAL_WORDING`, shared with the decision validator. |
| `gaps/runner.py` | Calls `discover_gaps` after the verdict with the remaining calls (DF-09). |

## Data contracts (as built)

| Contract | Fields and invariants |
| --- | --- |
| `GapSignal` | `signal_id` (`S1`, `S2`, …), `kind` (`author_reported_limitation`, `missing_evaluation`, `conflicting_findings`), `attribution`, `summary`, `field`, `basis_study_ids` (the studies whose own evidence states the gap; at least 1), `context_study_ids` (corroborating only), `evidence_ids` (at least 1), `quotes`, `tier` (`verified`, `abstract`), `key`. |
| `GapMetadata` | `revision_id`, `gap_id`, `basis_kind`, `attribution`, `qualitative_strength` (`tentative`, `moderate`, `conflict_driven`), `evidence_tier`, `scope_notes`, `examined_study_ids`, `signal_ids`, `support` (the support call's reason), `model_identity` (`signal_fallback` for fallback candidates). |
| `CandidateGapBundle` | `revision: CandidateRevision` with `previous_revision_id=None`, plus `metadata`; IDs must match. `gap_id` and `revision.id` are stable keys of the corpus, evidence and wording, so a replay produces the same IDs. |
| `GapDiscoveryResult` | `session_id`, `job_id`, `corpus_id`, `snapshot_id`, `candidates` (at most 5), `signals`, `rejected_proposals`, `enrichment`, `status` (`complete`, `partial`, `empty`, `failed`), `fallback_used`, `model`, `model_calls`, `input_tokens`, `output_tokens`, `elapsed_seconds`. The validator ties `status`, candidates, corpus and the fallback flag together. |

## Execution

1. **Bounded limitations read.** This step runs only when the runner passes `investigate` and `rebuild`, and at least 4 calls are left. For each study in order (the counterexample first, then by rank) that has indexed full text and no verified limitation, Engine 2's on-demand reader is asked one question: the authors' stated limitations or future work. Each request needs at least 2 calls (read and verify). 2 calls are always kept for steps 3–4. If any read ran, the Engine 3 snapshot is rebuilt, so verified answers become signals.
2. **Signals.** `extract_signals` produces only grounded signals (see the module docstring). Unknown cells and `metadata_only` studies never produce one. If there is no signal, the result is `empty` and no call is made.
3. **Synthesis.** One call receives the idea, the verdict context (the closest existing study for *not novel*) and the signals with quotes, all wrapped as data. It returns at most 5 proposals citing signal IDs.
4. **Step 1, deterministic.** A proposal is rejected for an unknown signal, worldwide-absence wording or a duplicate. A borrowed `author_reported` label is downgraded to `analyst_inference`, and the change is recorded.
5. **Step 2, support.** One call judges each surviving proposal against its cited signals' statements and quotes. Only `supported` survives; `not_supported` and `contradicted` are recorded in `rejected_proposals`.
6. **Strength and order.** A proposal is `conflict_driven` if it cites a conflict signal. It is `moderate` if two or more distinct basis studies state the gap themselves, otherwise `tentative`. The order is by strength, then by the first signal number, capped at 5.
7. **Fallback.** If the model cannot be called (call cap or failure after bounded retries) and signals exist, labelled `signal_fallback` candidates are built from the signals' own text, with status `partial`. Otherwise the status is `failed`.
8. **Storage.** The result is committed once in `StrategyStore` (strategy `gap_discovery`, document `@gaps`, key of idea and snapshot). A replay returns it with zero calls.

## Deviations from the original plan

- **Persistence.** Calls and the committed result use the existing Engine 2 SQLite ledger instead of new `gap_runs`, `gap_candidates` and `gap_attempts` tables. This avoids a shared schema migration and keeps the same write-ahead, budget and replay guarantees.
- **Step 2 (claim support).** One model call judges every surviving proposal. The Engine 2 clause checker was not reused, because rationales are short syntheses, not quotable claims.
- **Enrichment.** It is a bounded limitations read through the on-demand reader, not free `PassageRetriever` retrieval. In live runs 6 and 7, abstracts alone gave at most 2 thin limitation signals.
- **Signal quotes.** Quotes are kept up to 1,500 characters, not 400. The support call also receives each signal's statement, tier and study titles, and is told that a verified-tier statement counts as stated. In live run 7, the 400-character cut dropped the supporting sentence.
- **Call reserve (fast path).** The runner keeps 8 of its 18 Luna calls for this stage. The decision's checks are capped at 6 and stop short of the reserve. In live run 9, the checks used 7 of 15 calls, so no paper could be read. Run 8 had 8 calls and found 2 supported gaps. Luna averaged 12.5 s per call.
- **Missing-evaluation signals.** These come only from a study's own verified explicit-negative claim, corroborated by another study's evidence in the same field, so they are `author_reported` (the frozen `gap-v1` example).
- **Cost.** No `estimated_cost`, because the included Luna route has no per-call price. Tokens are recorded.

## Failure handling

| Condition | Observable behaviour |
| --- | --- |
| Zero grounded signals | `status="empty"`, no synthesis call. |
| Ungrounded, off-corpus, duplicate or worldwide-novelty proposal | Rejected with a reason in `rejected_proposals`; valid siblings survive. |
| Model unavailable or call cap reached | Labelled `signal_fallback` candidates (`partial`) when fallback is allowed and signals exist, otherwise `failed`. |
| Worker interruption mid-call | The reservation stays charged. The bounded retry uses the remaining budget. A replay returns committed candidates with the same IDs. |
| Snapshot of another session or job | `ValueError` before any call. |

The model receives the research idea, signal summaries, study titles and verified or abstract quotes. Raw ideas and passage text are not written to routine logs.

## Testing and verification

`tests/test_gap_discovery.py` covers the acceptance cases in [spec.md](spec.md). `tests/test_decision_first_engine4.py` covers the runner's budget split.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest tests.test_gap_discovery tests.test_decision_first_engine4 -v
.venv\Scripts\python -m unittest discover -s tests
```

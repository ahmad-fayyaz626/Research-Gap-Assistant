# 004 — Gap Discovery

**Status:** Implemented on the decision-first fast path (2026-12-11; call reserve 2026-12-12). GD-01 to GD-07 pass offline (`tests/test_gap_discovery.py`), and live runs 8, 11 and 12 returned supported gaps. The [plan](plan.md) records how the code deviates from the original design: the shared ledger instead of new tables, a bounded limitations read instead of free retrieval, and token counts instead of cost. **Amended 2026-12-11:** the first implementation is decision-first. It returns one verdict for the idea (*not novel* with a quoted counterexample, up to three *gap candidates*, or *insufficient evidence*) and requests targeted on-demand verification of the decisive studies. **Amended again 2026-12-11 (owner):** the five-candidate synthesis below is implemented and runs on every fast-path job after the verdict, whatever the verdict ([DF-09](../platform/decision-first/spec.md)). A *not novel* verdict no longer suppresses gaps. [Decision-first specification](../platform/decision-first/spec.md)

## Start here

Engine 4 takes the comparison matrix, typed NetworkX evidence graph, and conflict pairs from [Engine 3](../003-research-comparison/spec.md), inspects corpus passages via [local RAG](../002-research-understanding/rag/spec.md) when extra context is needed, and proposes up to five scoped candidate research gaps (`CandidateRevision`), each paired with a testable research question, rationale, and verified passage citations. It does not search external academic APIs or issue final verification verdicts.

1. [Engine 3](../003-research-comparison/spec.md) produces a validated `ComparisonSnapshot` for the starting `CorpusSnapshot`.
2. Milestone 6b synthesizes and validates candidate gaps from grounded comparison signals. Start with the [task list](tasks.md) once Engine 3 is merged, and follow the [plan](plan.md) for signal extraction, grounding checks, and SQLite replay.
3. [Engine 5](../005-evidence-verification/spec.md) challenges these candidate gaps by searching for both supporting and conflicting studies.

**Outcome.** Given a comparison snapshot for `corpus_id`, propose at most five scoped, passage-grounded candidate gaps with clear attribution (`author_reported` vs `analyst_inference`) and qualitative strength—never fabricating gaps out of empty matrix cells or claiming worldwide novelty.

## Scope and boundaries

This feature delivers the candidate-generation half of Milestone 6 in the [roadmap](../../ROADMAP.md). Follow [ARCHITECTURE.md](../../ARCHITECTURE.md) for passage grounding, non-inference from unknown fields, qualitative evidence assessment, and replay-safe budgets.

| Boundary | Responsibility |
| --- | --- |
| Engine 3 → gap discovery | Supply `ComparisonSnapshot` (`MatrixRow`s, NetworkX `GraphEdge`s, `ConflictPair`s, `unknown_summary`, `corpus_id`) and original `ResearchSession.idea`. |
| RAG → gap discovery | Provide corpus-scoped `PassageRetriever` lookups strictly filtered to `corpus_id` in `session_id` when additional passage context is required. |
| Signal extractor & reasoner | Extract candidate signals (recurring limitations, missing evaluations corroborated by positive evidence, comparable conflicts) and synthesize scoped candidates within model/time budgets. |
| Grounding validator | Enforce `<= 5` candidates, verify all cited `evidence_ids` resolve inside `corpus_id`, block gaps derived solely from `unreported`/`insufficient_evidence` cells, and check claim-rationale support. |
| Gap discovery → Engine 5 / UI | Persist `CandidateRevision` records (with `previous_revision_id=None`) and `GapMetadata` bound to `(job_id, corpus_id)`. |

## Inputs and outputs

**Inputs.** `session_id`, `job_id`, original `ResearchSession.idea`, `ComparisonSnapshot` for `corpus_id`, `PassageRetriever` port, configured `GapReasoner` model adapter, and remaining shared model/time budget.

**Outputs.** Persist and return a session-scoped `GapDiscoveryResult` containing:

- Up to **5** `CandidateGapBundle` items pairing a `CandidateRevision` (from [contracts.py](../../src/research_gap/contracts.py): `id`, `gap_id`, `previous_revision_id=None`, `corpus_id`, `claim`, `rationale`, `question`, `evidence_ids`) with `GapMetadata` (`basis_kind`, `attribution`, `qualitative_strength`, `examined_study_ids`, `scope_notes`, `model_identity`).
- Explicit attribution labels separating `author_reported` limitations directly stated in cited papers from `analyst_inference` cross-study syntheses.
- Diagnostic records (`rejected_proposals`, fallback usage flag, stage status `complete | partial | empty | failed`) and model consumption (`model_calls`, `model_tokens`, `elapsed_seconds`, `estimated_cost`).

**As built.** `GapDiscoveryResult` also carries `snapshot_id`, the extracted `signals` and the limitation reads (`enrichment`). It records `input_tokens` and `output_tokens` instead of `model_tokens`. It has no `estimated_cost`, because the included Luna route has no per-call price. `CandidateRevision.evidence_ids` are Engine 3 evidence IDs, not raw `Passage` IDs. For verified signals they are the claim citations in `ComparisonInput` (`CitedSpan.evidence_id`). For abstract signals they are the spans of `abstract_stated` cells (`observation.span.evidence_id`). Each carries the study, version, page or abstract location, offsets and the exact quote. The fast path stores the result inside `DecisionResult.gaps`.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| GD-01 | Propose **at most 5** scoped candidate gaps (`0..5`) per run. When the examined corpus supports fewer than 5 grounded candidates, publish only the validated ones rather than padding with ungrounded or duplicate proposals. |
| GD-02 | Ground every candidate in at least one verifiable signal: (a) recurring or explicit `author_reported` limitations (`REPORTS_LIMITATION`), (b) missing evaluations across comparable problem/method/dataset clusters corroborated by explicit/positive corpus evidence, or (c) comparable `ConflictPair`s. Empty matrix cells, `unreported` fields, `insufficient_evidence` fields, or `metadata_only` exclusions **alone** must never generate a candidate gap. |
| GD-03 | Explicitly label each candidate's primary basis as `author_reported` or `analyst_inference` (and retain per-rationale attribution) so downstream verification and dashboard readers distinguish paper-stated limitations from cross-paper inferences. |
| GD-04 | Express every candidate `claim` and `question` strictly as a scoped statement about the examined literature (`corpus_id`), avoiding absolute worldwide-novelty claims ("no prior work has ever..."). Anchor `evidence_ids` to `Passage`s inside `corpus_id`. |
| GD-05 | Assess candidate strength qualitatively (`tentative`, `moderate`, `conflict_driven`) with explicit scope limitations (e.g., `"supported by single-study limitation only"`). Do not assign uncalibrated numerical novelty scores or arbitrary numerical cutoffs. |
| GD-06 | Validate every reasoner proposal in two steps before saving: (1) verify all cited `evidence_ids` belong to `Passage`s inside `corpus_id` in `session_id` and do not reference solely `unreported`/`insufficient_evidence` fields; (2) verify the cited passage text actually supports the stated `rationale` (treating LLM JSON and passage text as untrusted data). Reject failing proposals cleanly without dropping valid siblings. |
| GD-07 | Reserve model calls and tokens in SQLite before dispatch; enforce shared limits and retry bounds. If the configured model fails after bounded retries, generate candidates strictly from deterministic grounded signals only when fallback is permitted (and label `model_identity="signal_fallback"`). Commit validated candidates atomically keyed by `(job_id, corpus_id)` so replay preserves results without duplicating calls or IDs. |

## Acceptance criteria

Exercise these cases offline with frozen `ComparisonSnapshot` and `Passage` fixtures, a mocked `GapReasoner` adapter, and a temporary SQLite database.

| Case | Observable result |
| --- | --- |
| Empty/unknown cell guard (`GD-02`) | A `ComparisonSnapshot` whose matrix differs only via `unreported`, `insufficient_evidence`, or `unavailable` cells produces `status="empty"` and `candidates=()`—both deterministically and when a mocked LLM proposes a gap citing only those unknown cells. |
| Grounded single-study limitation (`GD-03`, `GD-04`, `GD-05`) | Feeding `edge-latency-v1` (`starting-v1`) produces a scoped candidate matching `gap-v1` (`author_reported`, qualitative strength `"tentative"`, citing `reported-limitation`), never claiming universal novelty. |
| Two-step grounding rejection (`GD-06`) | If a mocked LLM returns 3 proposals—one citing an off-corpus `passage_id`, one citing a real passage that contradicts/does not support the rationale, and one valid grounded proposal—only the valid proposal is committed and the other two are recorded in `rejected_proposals`. |
| Candidate cap & conflict signal (`GD-01`, `GD-02`) | A snapshot yielding `8` grounded limitation/conflict signals returns deterministically ordered top `5` candidates with `len(candidates) == 5`. |
| Model failure fallback & replay (`GD-07`) | Simulated model outage invokes labelled `signal_fallback` when grounded signals exist (or returns `failed`/`empty` cleanly if none); interrupting after budget reservation and resuming does not double-charge or emit duplicate `gap_id`s. |

## Proposed defaults

1. **Candidate ceiling.** Propose up to `5` candidates (`0..5`) per initial analysis run.
2. **Qualitative tiers.** Use `"tentative"` (single-study limitation/gap), `"moderate"` (multi-study recurring pattern), and `"conflict_driven"` (comparable conflicting findings).
3. **Deterministic signal priority.** Prefer multi-study conflicts and recurring author-reported limitations ahead of single-study limitations when ranking beyond 5 raw signals.

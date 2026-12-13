# Decision-first fast path — implementation plan

**Status:** Approved 2026-12-11; phases 0–6 implemented and committed on `feature/engine-3`. Requirements are in [spec.md](spec.md). This plan describes the code as built.

## Order of work

Each phase was tested and recorded in [verification.md](verification.md) before the next one started.

| Phase | Scope | Main files |
| --- | --- | --- |
| 0 | Live measurement of concurrency and reply format | Scratch probe only; results in [spec.md](spec.md#measured-basis-phase-0-2026-12-11) |
| 1 | Documents | `ARCHITECTURE.md`, `ROADMAP.md`, this folder, amendments in specs 002–004 |
| 2 | Engine 2 | `understanding/preliminary.py`, `understanding/strategy_model.py`, `acquisition/service.py`, `understanding/field_profiles.py` |
| 3 | Engine 3 | `comparison/contracts.py`, `matrix.py`, `graph.py`, `gaps.py`, `invariants.py`, `engine.py`, frozen datasets `-v2`, `comparison_evaluation.py` |
| 4 | Engine 4 decision | `src/research_gap/gaps/` (contracts, brief, reasoner, validator, decide) |
| 5 | Runner and live acceptance | `gaps/runner.py`, `gaps/__main__.py`, `verification.md` |
| 6 | Literature gaps (DF-09) and call reserve | `gaps/signals.py`, `gaps/literature.py`, `gaps/runner.py`; Engine 1 RD-12 in `discovery/workflow.py` |

## Stage flow

```text
discovery job (worker --discover)        1 Luna call, about 50 s
  └─ python -m research_gap.gaps
       1 screen    run_preliminary_profiles(limit=12, sentence_references=True)   3 calls, 5 in flight
       2 acquire   AcquisitionService.run(full_text_studies=..., full_text_target=3)  0 calls
       3 index     PassageIndex.index (local BGE, ChromaDB + FTS5)                   0 calls
       4 compare   ComparisonEngine.run -> snapshot, pinned once per corpus         0 calls
       5 decide    make_decision: brief -> reasoner -> validator -> run_checks -> rebuild -> finalize
                   1 call (+1 retry); checks + 1 answer judgement <= min(6, 18 - 8 - screening - decision)
       6 gaps      discover_gaps: enrich_limitations -> rebuild -> extract_signals ->
                   synthesis -> step-1 validation -> support -> rank, cap 5      the remaining calls, at least 8
```

## Engine 2

- **Sentence splitter.** `abstract_sentences(text)` returns `(start, end)` pairs. It breaks after `.`, `!` or `?` followed by whitespace and an uppercase letter, digit, bracket or quote. Offsets index the stored discovery abstract, so `resolve_abstract_span` needs no change.
- **`screening_v3`.** New reply contracts cite sentence IDs. Interpretation produces the existing `PreliminaryPaper` and `AbstractSpan`, so the handoff and Engine 3 adapter read v3 results without change. A job that already holds a `screening` or `screening_v2` run keeps replaying it. Absence-only values are withheld as `absence_statement`.
- **Ranked subset.** `run_preliminary_profiles(..., limit=12)` screens the top `limit` studies by `rank`. `PreliminaryRun.unscreened_study_ids` lists the others; the default is empty, so older saved runs still validate.
- **Concurrency.** `OmniRouteExtraction` has a `burst` attribute (default 1, fast path 5) and a lock around pacing. With `burst > 1` the spacing rule allows up to `burst` dispatches together. The 62-second window of six dispatches is unchanged.
- **Screening timeout.** A screening call may wait `max(settings.timeout, 90)` seconds.
- **Decisive acquisition.** `AcquisitionService.run(..., full_text_studies=None, full_text_target=None)` keeps the earlier behaviour when both are `None`. Otherwise it tries PDFs only for the listed studies, in order, until `full_text_target` full-text documents are committed. Each distinct PDF link is tried once per study. Other studies are committed from their scored abstract with `failure_reason="full_text_not_requested"`.

## Engine 3

- New cell status `abstract_stated`, produced from a resolved screening observation of the scored version when no verified claim exists for the field. The cell carries the observation value, its abstract evidence ID and `evidence_tier="abstract"`.
- Claim nodes for abstract observations, with an edge of the field's type marked `tier="abstract"`. Abstract edges are excluded from labels, entity edges, support counts and conflict detection.
- Gap checks: a field whose best evidence is `abstract_stated` gives at most `tentative`.
- Invariant INV-11: no abstract-tier edge or cell contributes to an established gap, a support count or a conflict.
- Rule revisions are bumped, which changes `config_digest`. Frozen datasets have `-v2` copies with re-derived expected outputs; `-v1` files are untouched.

## Engine 4 (`src/research_gap/gaps/`)

| File | Contents |
| --- | --- |
| `contracts.py` | Decision: `DecisionReply` (strict reasoner reply), `EvidenceRef`, `DecisionBrief`, `VerificationCheck`, `Counterexample`, `Candidate`, `DecisionResult` (its validator enforces verdict consistency). Literature gaps: `GapSignal`, `GapSynthesisReply`, `GapSupportReply`, `GapMetadata`, `CandidateGapBundle`, `GapDiscoveryResult`. Shared `CandidateRevision` is reused from `research_gap/contracts.py`, which is unchanged. |
| `brief.py` | Deterministic compact view of the screened studies in a snapshot. Each verified claim or abstract statement gets an alias `E1`, `E2`, … with its field, tier, value and quote; unknown fields are listed by name only. `brief_payload(brief, quote_characters)` cuts quotes. |
| `reasoner.py` | `structured_call`: one reserved, replayable Luna call through the Engine 2 adapter, with bounded retry on invalid output. `decide` makes the decision call; `fitted_brief_payload` shortens quotes 400 → 250 → 150 only when the request would not fit the context. |
| `validator.py` | Aliases exist and belong to the cited study; the counterexample matches all three facets; no universal-absence wording; `author_reported` needs a cited limitation; checks only on cited studies; at most 3 candidates. |
| `decide.py` | `make_decision`: brief, reasoner, validator, targeted checks (`run_checks`, at least 2 calls per request), the answer judgement (`judge_answers`, one batched call, DF-T8), snapshot rebuild, deterministic verdict and tiers (`finalize`). `confirmed(check)` is the rule for a confirming check: status `verified`, verdict `fully_supported` and answer `confirms`. Results are stored under the key prefix `result-v2:`. |
| `signals.py` | `extract_signals`: author-reported limitations, missing evaluations (a study's own explicit negative, corroborated by another study's evidence in the same field), and Engine 3 conflict pairs. Never unknown cells. At most 30 signals, quotes up to 1,500 characters. |
| `literature.py` | `discover_gaps`: bounded limitation reads (`enrich_limitations`), signals, synthesis, step-1 deterministic validation, step-2 support call, qualitative strength, ranking, cap of 5, `signal_fallback`, storage. |
| `runner.py` | `prepare` (stages 1–4) and `run_fast_path` (stages 5–6); budget constants; snapshot pinning. |
| `__main__.py` | The CLI (`python -m research_gap.gaps`). |

## Budget constants

Change a budget only through these constants. Then update [spec.md](spec.md), `ARCHITECTURE.md` and the tests that assert it.

| Constant | Value | File |
| --- | --- | --- |
| `MAX_LUNA_CALLS` | 18 | `gaps/runner.py` |
| `GAP_RESERVE` | 8 | `gaps/runner.py` |
| `SCREENED_STUDIES`, `FULL_TEXT_TARGET`, `FULL_TEXT_TRIES` | 12, 3, 6 | `gaps/runner.py` (CLI flags override) |
| `DECISION_OUTPUT_TOKENS` | 2,500 (minimum output reserve for the decision and gap calls) | `gaps/runner.py` |
| `MAX_VERIFICATION_CALLS`, `MAX_CANDIDATES`, `MAX_GAPS` | 6, 3, 5 | `gaps/contracts.py` |
| `QUOTE_CHARACTERS`, `QUOTE_LADDER` | 400; (400, 250, 150) | `gaps/brief.py` |
| `QUOTE_CHARACTERS`, `MAX_SIGNALS` | 1,500; 30 | `gaps/signals.py` |
| `ARXIV_BACKOFF` | 10 s after an HTTP 429 without `Retry-After` | `discovery/workflow.py` |

The call arithmetic is `decision call_budget = 18 − 8 − screening calls`, and the checks and the answer judgement together take `min(6, call_budget − decision calls)`, one of which is kept for the judgement. The gap stage gets `max(0, 18 − calls used so far)`. Each limitation read needs at least 2 calls, and 2 calls are always kept for synthesis and support.

## Where results are stored

There are no new tables. Everything is in the Engine 2 strategy ledger (`engine2_strategy_plans` and its reservation rows) through `StrategyStore`, scoped by session and job.

| Strategy | Document and key | Content |
| --- | --- | --- |
| `decision` | `@decision`, key `result-v2:` + idea and pinned snapshot; `@decision:answers` for the judgement call | `DecisionResult` without the gaps |
| `gap_discovery` | `@gaps`, `result:` + key of idea and snapshot | `GapDiscoveryResult` (the Engine 5 input) |
| `fast_path` | `@fast_path`, `initial_snapshot:<corpus_id>` | The pinned first snapshot of a corpus |
| `on_demand` | per check | Targeted checks and limitation reads |

Engine 3 snapshots are stored by `ComparisonRepository`. The simplest way to read a finished result is to run the CLI again: it replays with zero calls and prints the full `DecisionResult` with `gaps`.

## Tests

| File | Covers |
| --- | --- |
| `tests/test_decision_first_engine2.py` | Sentence references, ranked subset, burst pacing, quota stop, selective acquisition |
| `tests/comparison/test_abstract_tier.py` | Abstract tier, INV-11 |
| `tests/test_decision_first_engine4.py` | Brief, validator, verdict rules, checks within budget, quote ladder, runner budget and replay |
| `tests/test_gap_discovery.py` | GD-01 to GD-07 acceptance cases, enrichment, fallback, interruption replay |

Persist the dashboard profile at submission. Use ranked groups of at most three, limited by remaining target. Respect host pacing, serialize parsing and commit in rank order under the existing job lock. Preserve the stage deadline.

For new dashboard jobs supply readable version availability to the reasoner, prioritize distinct cited studies for the leading candidate, cap enrichment to the reserved budget and display recorded checks and final decisions separately.

Restore dispatch history before concurrent screening. Compact repeated quote context before giving up on a large decision. In interactive verification, bound plan retries and persist revision-specific fallback counter queries with the plan. Display assessment failures and actual search coverage.

Request concise statements. Reject incomplete assessment candidates on new interactive runs. Mark visibly truncated historical statements in the dashboard.

Include the proposed question in the existing interactive support call and ask for an explicit limitation, conflict or missing evaluation. Preserve controls and evidence requirements.

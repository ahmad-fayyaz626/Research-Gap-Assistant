# 005 — Evidence Verification

**Status:** Proposed for team review.

## Start here

Engine 5 acts as an adversarial critic over the candidate gaps proposed by [Engine 4](../004-gap-discovery/spec.md). Across at most two verification rounds, it searches both within the existing corpus and externally (or across a frozen discoverable pool) for supporting and conflicting studies, passes newly discovered studies through [Document Processing](../002-research-understanding/document-processing/spec.md), [RAG](../002-research-understanding/rag/spec.md), [Engine 2](../002-research-understanding/spec.md), and [Engine 3](../003-research-comparison/spec.md), reassesses all candidates against the updated corpus, and records final `Decision` verdicts tied to the exact corpus version examined. It does not alter past decisions retroactively or bypass citation validation.

1. [Engine 4](../004-gap-discovery/spec.md) produces up to five scoped `CandidateRevision`s bound to the starting `CorpusSnapshot`.
2. Milestone 7 runs Engine 5's dual-sided verification, corpus reconciliation, and decision tracking. Start with the [task list](tasks.md) once Milestones 3–6 are complete, and follow the [plan](plan.md) for budget sharing, refinement chains, and SQLite replay.
3. [Milestone 8](../platform/frontend/spec.md) presents each candidate's revision history, supporting and conflicting passages, and final decision.

**Outcome.** Given candidate gaps and a starting corpus, stress-test every candidate against both supporting and disconfirming evidence within the global study budget (`<= 45` total attempted studies), returning `retain`, `refine`, `reject`, or `uncertain` decisions backed by verifiable passage citations and pinned to the exact final `CorpusSnapshot`.

## Scope and boundaries

This feature delivers Milestone 7 in the [roadmap](../../ROADMAP.md). Follow [ARCHITECTURE.md](../../ARCHITECTURE.md) for the `2`-round / `10`-new-studies-per-round / `45`-total-studies limits, dual-sided search, refinement recheck rules, early stopping, and replay-safe accounting.

| Boundary | Responsibility |
| --- | --- |
| Engine 4 → critic | Supply initial `CandidateRevision`s (`0..5`), starting `CorpusSnapshot`, `ComparisonSnapshot`, and remaining global run budgets (`study_attempts`, calls, tokens, time). |
| Critic → providers / frozen pool | Formulate bounded supporting and counterexample search queries respecting session date/language filters, using either live adapters (OpenAlex, Semantic Scholar, arXiv) or a frozen discoverable pool. |
| Critic → Milestone 4 + Engine 2 + Engine 3 | Route newly discovered unique studies (up to `10`/round, capping total attempted studies at `45`) through acquisition, indexing, profile extraction, and comparison matrix/graph rebuild. |
| Reassessment & decision validator | Re-evaluate **all** active candidates whenever `CorpusSnapshot` advances, enforce `Decision` invariants (`contracts.py`), and force re-evaluation after any claim refinement (`refine`). |
| Critic → SQLite / Dashboard | Persist `CandidateRevision` chains, per-corpus `Decision` rows, round search coverage, final `corpus_id`, and resource usage. |

## Inputs and outputs

**Inputs.** `session_id`, `job_id`, original `ResearchSession`, starting `CorpusSnapshot` and `ComparisonSnapshot`, initial `CandidateRevision`s (`<= 5`), provider adapters (or frozen evaluation pool), Milestone 4/Engine 2/Engine 3 pipeline services, replaceable `CriticModel` adapter, and `VerificationLimits` (`max_rounds = 2`, `max_new_studies_per_round = 10`, `max_total_studies = 45`, plus model/provider/time limits).

**Outputs.** Persist and return a session-scoped `VerificationResult` containing:

- Complete `CandidateRevision` chains linking each narrowed claim (`previous_revision_id`) to its original `gap_id` and `corpus_id`.
- Per-corpus and final `Decision` records (`retain`, `refine`, `reject`, `uncertain`) enforcing disjoint `supporting_ids` and `conflicting_ids`, with final verdicts tied to `final_corpus_id`.
- Round-by-round `RoundOutcome` records showing queries dispatched (both supporting and disconfirming), per-source provider coverage (`complete`, `partial`, `failed`, `unattempted`), newly attempted vs successfully analyzed studies, and `corpus_id` transitions.
- Explicit early-stopping reasons, incomplete-search caveats, remaining study slots, and total model/provider/time/cost usage.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| EV-01 | Enforce global verification caps in application logic: at most **2 verification rounds** shared across all candidates, at most **10 newly attempted unique studies per round** across all candidates, and at most **45 total unique attempted studies** for the entire run (alongside call, token, and elapsed-time bounds). |
| EV-02 | Before issuing external searches, assess all candidates against existing stored evidence in the current `ComparisonSnapshot` and `PassageRetriever` (`corpus_id`). When searching externally for unresolved candidates, generate **both** supporting queries and disconfirming counterexample queries while preserving session date/language filters. |
| EV-03 | Deduplicate critic search hits against `study_attempts` already recorded in the job before calling Milestone 4 so already-attempted studies consume zero new study slots. Pass genuinely new unique studies (up to remaining round/global caps) through the exact same Milestone 4 (acquisition + RAG) and Engine 2 (extraction + citation verification) pipeline—never bypassing verification on unindexed snippets. |
| EV-04 | Whenever newly ingested documents are committed, mint an incremented immutable `CorpusSnapshot` (`corpus_id`), run Engine 3 to rebuild the matrix and NetworkX graph, and **reassess every active candidate** against the updated corpus before opening another search round or finishing. Evidence found while investigating one candidate must be able to retain, refine, or reject another candidate. |
| EV-05 | Enforce `Decision` rules from [contracts.py](../../src/research_gap/contracts.py) and [fixture.py](../../src/research_gap/fixture.py): `supporting_ids` and `conflicting_ids` must be disjoint; `retain` requires `len(supporting_ids) >= 1`; `reject` requires `len(conflicting_ids) >= 1`; all cited passages must exist in `Decision.corpus_id`; and `Decision.corpus_id` must contain all documents referenced by `CandidateRevision.corpus_id`. |
| EV-06 | When partial counterevidence or narrower evidence warrants narrowing a claim, record `Decision(outcome="refine", ...)` on the old revision and create a new `CandidateRevision` with `previous_revision_id` pointing to the prior revision and the same `gap_id`. A decision made on the old wording **never** validates the new wording; the new revision must be rechecked against stored/new evidence (or assigned `uncertain` if budgets end). |
| EV-07 | Stop searching a candidate early as soon as decisive evidence resolves it (`reject` via decisive counterexample, or `retain` with sufficient corroborated support), reallocating remaining round capacity to unresolved candidates. |
| EV-08 | Report incomplete or failed critic searches explicitly per provider and round. A failed, timed-out, or rate-limited search supplies **zero evidence** that a gap exists (`retain` cannot rely on search absence); unresolved candidates remain `uncertain` when budgets exhaust or evidence is inconclusive. |
| EV-09 | Reserve provider calls, model calls/tokens, and study slots in SQLite before external dispatch; commit round searches, new corpus snapshots, revisions, and decisions atomically. On worker restart, resume from committed round/candidate state without duplicating study attempts, revisions, or budget charges. |

## Acceptance criteria

Exercise these cases offline with frozen provider/discoverable-pool responses (including `edge-latency-v1`), a controlled `CriticModel`, a fake clock, and temporary SQLite databases.

| Case | Observable result |
| --- | --- |
| All four outcomes & `edge-latency-v1` (`EV-05`, `EV-06`) | Running Engine 5 on a multi-candidate fixture exercises `retain`, `refine`, `reject`, and `uncertain`. Running `edge-latency-v1` advances `starting-v1` to `expanded-v2` and transitions `gap-v1` from `uncertain` to `reject` citing `known-counterexample`. |
| Refinement recheck invariant (`EV-06`) | Refining `rev-1` creates `rev-2` (`previous_revision_id="rev-1"`). `rev-2` undergoes fresh verification against the current corpus; if budget ends before verification completes, `rev-2` receives `uncertain` rather than inheriting `rev-1`'s support. |
| Cross-candidate reconciliation (`EV-04`) | Searching on behalf of candidate A retrieves a study that Engine 3 incorporates into `corpus-v2`, causing candidate B to flip from `uncertain` to `reject` (or `retain`) during reassessment. |
| Caps & early stopping (`EV-01`, `EV-03`, `EV-07`) | Rejecting candidate A in Round 1 emits zero Round 2 searches for A. Across 2 rounds, new unique studies never exceed `10`/round, previously attempted studies consume `0` slots, and total attempted studies never exceed `45`. |
| Outage honesty & crash replay (`EV-08`, `EV-09`) | Simulating a 3-provider outage in critic search leaves unverified candidates `uncertain` (never `retain`). Killing the worker mid-Round 1 and resuming recovers committed studies, corpus snapshots, and revisions without double-counting. |

## Proposed defaults

1. **Verification round budget.** `2` rounds max across all candidates; up to `10` new unique attempted studies per round; global run ceiling of `45` total unique attempted studies.
2. **Balanced search allocation.** Share per-round study slots fairly across active unresolved candidates (`round-robin` per round), issuing at least one counterexample query per unresolved candidate before extra supporting queries.
3. **Final verdict completeness.** Every active candidate's latest `CandidateRevision` must receive a recorded `Decision` citing the run's `final_corpus_id` before Engine 5 marks the stage complete.

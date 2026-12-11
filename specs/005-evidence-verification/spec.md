# 005 — Evidence Verification

**Status:** Not started. The requirements below stand. The decision-first amendment that follows was approved by the owner on 2026-12-12. The EV-C budget values are fixed after the first live probe (EV-T00).

## Decision-first amendment (approved 2026-12-12)

Engines 1–4 now run as the [decision-first fast path](../platform/decision-first/spec.md). This amendment fits Engine 5 to that path without changing EV-01 to EV-09.

| ID | Proposal |
| --- | --- |
| EV-A · Placement | Engine 5 is a separate, opt-in command run on the same job after the fast path, for example `python -m research_gap.verification`. The verdict and literature gaps never wait for it (as DF-A). |
| EV-B · Input | The fast path's stored `GapDiscoveryResult` (`DecisionResult.gaps`): 0–5 first `CandidateRevision`s with `GapMetadata`. Also its `corpus_id`, its final snapshot (`DecisionResult.final_snapshot_id`), and the verdict for context. `signal_fallback` candidates are verified like the others. The decision's own candidates are not Engine 5 input, because the verdict already has its targeted checks. |
| EV-C · Luna budget | At most **16** Luna calls and a target of about **8 minutes** for 2 rounds. Per round, that is 1 call to plan queries for all active candidates and 2 to screen up to 10 new abstracts (batches of 5, concurrent). Up to 4 more go on targeted full-text checks of decisive new studies, at 2 per check, and 1 reassesses every candidate. Measure this live, as in Phase 0, before fixing the values. |
| EV-D · Reuse | New studies go through the same steps as the fast path. These are the provider adapters (OpenAlex, CORE, arXiv with RD-12), sentence-reference screening, selective full text (at most 2 PDFs per round), the indexer, Engine 2's on-demand reader and the Engine 3 rebuild. |
| EV-E · Evidence tier | A `Decision` resting only on abstract evidence is labelled as abstract tier, as for *not novel* (DF-B). It becomes verified only when an on-demand check fully supports it. *This touches the evidence policy.* |
| EV-F · Study slots | The fast path admits all 25 shortlisted studies to `study_attempts`, including those committed from their abstract. That leaves 20 slots, exactly 2 rounds of 10 (EV-01). |

### Facts the implementer needs (as built, 2026-12-12)

- **Where the candidates are.** The candidates are stored in the Engine 2 strategy ledger under strategy `gap_discovery`, document `@gaps`, keyed by idea and snapshot. Re-running `python -m research_gap.gaps` on the job replays the whole result with zero calls. See [where results are stored](../platform/decision-first/plan.md#where-results-are-stored).
- **What `evidence_ids` mean.** They are Engine 3 evidence IDs, not `Passage` IDs: verified claim citations (`CitedSpan.evidence_id` in `ComparisonInput`) or abstract spans of `abstract_stated` cells. `Decision.supporting_ids` and `conflicting_ids` should use the same ID space. Check EV-05's corpus membership against the Engine 3 input of `Decision.corpus_id`.
- **New corpus versions.** `AcquisitionRepository` derives the corpus ID from the set of committed documents. Committing a new study's document therefore mints a new `CorpusSnapshot`, and `ComparisonEngine.run(repo, corpus_id, index_config_key)` rebuilds the matrix and graph for it.
- **Acquisition entry point.** `AcquisitionService.run` accepts only the discovery shortlist and admits at most 25 studies. Engine 5 needs an entry point for critic studies that calls `AcquisitionRepository.admit(..., limit=45)`, which already enforces the 45 ceiling.
- **One document per study.** `source_documents` keeps one document per study (primary key session, job, study). An existing abstract-only study cannot be re-read in full text in the same job without a coordinated SQLite migration and owner approval. Engine 5 can add new studies, but cannot upgrade old ones.
- **Rate limits.** Luna allows six dispatches per rolling 62 s, with up to 5 in flight. The included route only. A payment or quota error stops dispatch.
- **Shared contracts.** `CandidateRevision` and `Decision` in `contracts.py` already fit and need no change.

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
| Critic → providers / frozen pool | Formulate bounded supporting and counterexample search queries respecting session date/language filters, using either live adapters (OpenAlex, CORE, arXiv) or a frozen discoverable pool. |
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

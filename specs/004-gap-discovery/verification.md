# Engine 4 — verification and handoff

**Status:** Engine 4 runs the decision-first verdict and then, whatever the verdict, the literature gap discovery below (GD-01 to GD-07, owner decision 2026-12-11). Both are in `src/research_gap/gaps/`. Live runs are recorded in the [decision-first verification](../platform/decision-first/verification.md).

## How Engine 4 works

```text
ComparisonSnapshot (Matrix, NetworkX Graph, Conflicts)
  -> Deterministic grounded signal extraction (rejects unknown-only cells)
  -> Optional corpus-scoped RAG context -> GapReasoner (<= 5 structured proposals)
  -> Two-step grounding validator (corpus scope + claim support + attribution tags)
  -> Atomic SQLite commit of CandidateRevisions for Engine 5 verification
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| GD-V01 · Unknown-cell guard | Snapshot containing only `unreported`, `insufficient_evidence`, and `unavailable` cells produces `0` signals and `0` candidates even if a stubbed model tries to propose one. | GD-02 |
| GD-V02 · Grounding & scope filter | Proposals citing off-corpus passages, wrong sessions, or irrelevant quotes are rejected in `rejected_proposals` while valid siblings survive. | GD-04, GD-06 |
| GD-V03 · Attribution & cap | `author_reported` vs `analyst_inference` tags and qualitative tiers (`tentative`, `moderate`, `conflict_driven`) remain accurate; `8` raw signals cap cleanly to `5`. | GD-01, GD-03, GD-05 |
| GD-V04 · Fallback & crash replay | Model failure invokes labelled `signal_fallback` when signals exist; interrupting mid-call keeps unresolved attempt visible and resumes without duplicating candidates. | GD-07 |
| GD-V05 · `edge-latency-v1` handoff | `starting-v1` produces a valid `CandidateRevision` citing `reported-limitation` ready for Engine 5 verification. | GD-01–07 |

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit/revision, commands, and pass/fail results recorded here.
- [ ] Every emitted `CandidateRevision` passes `contracts.py` and `FrozenExample` scoping rules.
- [ ] Handoff reviewed by Engine 5 owner before closing Milestone 6b.

## Log

### 2026-12-11 · Literature gap discovery implemented (GD-01 to GD-07)

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest test_gap_discovery test_decision_first_engine4 -v
.venv\Scripts\python -m unittest discover -s tests
```

**Result:** 9 gap-discovery tests and 14 decision tests pass. Full suite: 441 tests, 4 skipped, no failures.

| Check | Test | Result |
| --- | --- | --- |
| GD-V01 Unknown-cell guard | `test_unknown_cells_alone_produce_no_signal_and_no_call` | 0 signals, `empty`, no model call |
| GD-V02 Grounding and scope | `test_two_step_grounding_keeps_only_the_valid_sibling`, `test_universal_wording_and_borrowed_attribution_are_handled`, `test_a_snapshot_of_another_job_is_refused` | An unknown signal, an unsupported proposal and worldwide wording are rejected with reasons; the valid sibling survives; another job's snapshot is refused |
| GD-V03 Attribution and cap | `test_candidates_are_ranked_by_strength_and_capped_at_five` | 8 signals give 5 candidates; `conflict_driven` ranks before `tentative`; a borrowed `author_reported` label is downgraded |
| GD-V04 Fallback and replay | `test_model_outage_falls_back_to_labelled_signal_candidates_and_replays`, `test_fallback_can_be_refused_and_the_call_cap_is_respected`, `test_interrupted_call_resumes_without_duplicate_candidates` | `signal_fallback` is labelled; replay makes 0 calls; refusing the fallback gives `failed`; the call cap is honoured; after an interruption the unresolved call stays recorded and no candidate is duplicated |
| GD-V05 `edge-latency-v1` handoff | `test_grounded_single_study_limitation_matches_gap_v1` | `starting-v1` gives one `author_reported`, `tentative` `CandidateRevision` citing `reported-limitation`, with `previous_revision_id=None` |

**Remaining.**

- Engine 5 is not built, so the handoff is checked by contract only.
- (The enrichment was added later the same day; see below.)

### 2026-12-11 · Enrichment, signal quotes and live acceptance

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest test_gap_discovery test_decision_first_engine4 -v
.venv\Scripts\python -m unittest discover -s tests
```

**Result:** 10 gap-discovery tests and 16 Engine 4 tests pass. Full suite: 447 tests, 4 skipped, no failures.

| Check | Test | Result |
| --- | --- | --- |
| GD-V06 Bounded enrichment | `test_limitations_are_read_from_full_text_within_the_call_cap` | With 6 calls, the counterexample is read first, a study without full text is skipped, 4 calls are read and 2 are left for synthesis and support, and the snapshot is rebuilt once. With 3 calls nothing is read. |
| Replay after enrichment | `test_replay_uses_the_pinned_first_snapshot_not_a_fresh_build`, `test_the_pin_records_the_first_snapshot_once` | The runner pins its first Engine 3 snapshot per corpus and reuses the stored snapshot on replay |

**Live runs** (provider demonstrations, not experiments; same idea as decision-first live run 5; details in the [decision-first log](../platform/decision-first/verification.md)):

| Run | Gap calls | Signals | Gaps | Why |
| --- | --- | --- | --- | --- |
| 6 | 1 | 1 | 0 (`empty`) | The only signal was the screening artefact "The abstract states no explicit limitations." Fixed by the screening absence guard (DF-02). |
| 7 | 4 | 2 (1 from a full-text read) | 0 (`empty`) | The support call rejected the proposal because the 400-character quote cut dropped the supporting sentence. Fixed (quotes up to 1,500 characters, statements passed). |
| 8 | 8 | 2 (both verified, from full-text reads) | **2** (`complete`, `author_reported`, `tentative`) | Grounded future-work gaps: multiple early exits under a battery-dependent threshold policy; joint precision and exit-threshold adaptation. A replay made 10 new calls; fixed by the snapshot pin. |
| 9 | 2 | 1 | 0 (`empty`) | The decision's checks used 7 calls, leaving 2: no enrichment read. The support call correctly rejected a proposal that described the study from its title. Replay: 0 new calls, identical output. |

**Remaining.**

- (Resolved 2026-12-12, see below.) The gap stage got only what the decision left under the 15-call cap (run 9).
- Engine 5 is not built.

### 2026-12-12 · Gap call reserve and live runs 10–12

The fast path now keeps 8 of 18 calls for this stage (decision checks capped at 6). Commands, tests and full details: [decision-first log](../platform/decision-first/verification.md).

| Run | Gap calls | Limitation reads | Signals | Gaps | Why |
| --- | --- | --- | --- | --- | --- |
| 10 | 2 | 1 (`evidence_found_unverified`) | 0 | 0 (`empty`) | Only 1 full text: the arXiv lookup failed (fixed by the RD-12 backoff). |
| 11 | 8 | 3 (2 verified) | 4 | **2** (`complete`) | Simulation-only evaluation with hardware measurements still needed; multiple early exits as future work. |
| 12 | 9 | 3 (all verified) | 3 | **1** (`complete`, `moderate`) | Multiple early exits under a finite-battery policy. |

**Remaining.**

- Every live gap so far comes from author-reported limitations; no `conflict_driven` gap has appeared live.
- Engine 5 is not built.

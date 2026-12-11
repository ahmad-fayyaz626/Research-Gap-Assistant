# Engine 4 — verification and handoff

**Status:** The approved decision-first Engine 4 (2026-12-11) is implemented in `src/research_gap/gaps/`. Its 14 offline tests pass, and its checks and run log are in the [decision-first verification](../platform/decision-first/verification.md). The proposal-and-revision design below is superseded where it conflicts. The live acceptance run has not run.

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

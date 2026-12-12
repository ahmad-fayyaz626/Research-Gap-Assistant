# EV-T04 · Critic study registry and shortlist seam

**Depends on:** EV-T03, **owner approval of EV-L** · **Requirements:** EV-03, EV-D, EV-L, F1, F2, F3, F7 · **Status:** Not started

## Goal

Make a study found by the critic visible to every stage that today only knows the discovery shortlist. Do this without changing anything for jobs that have no Engine 5 data. This is the only task that edits other engines' code, so it goes first and alone.

## Inputs and outputs

- `registry.register(repo, round, studies: tuple[RankedStudy, ...], ledger)` writes `@critic_studies / round:<r>` (idempotent). The critic's `RankedStudy.rank` values continue after the shortlist (26, 27, …), and `score` is the critic ranker score.
- `registry.critic_studies(repo) -> tuple[RankedStudy, ...]` returns the critic studies in round, then rank, order. It reads only the stored plans, with no model.
- `job_studies(repo) -> tuple[RankedStudy, ...]` returns `discovery.selected` followed by `critic_studies(repo)`. It is placed in `understanding/preliminary.py`, next to `_shortlist`, so that `understanding` does not import `verification`. It reads the ledger rows directly.

## Edits outside `verification/` (EV-L)

| File | Change | Must stay the same |
| --- | --- | --- |
| `understanding/preliminary.py` | `resolve_abstract_span` and `find_paper_evidence` look studies up in `job_studies`. `load_preliminary_profiles` returns the stored fast-path screening result **plus** the papers of every `verification_screening` round result, as one `PreliminaryRun` whose `usage` is still the fast-path screening usage. A new helper, `load_critic_screening(repo)`, returns the critic part on its own. | `run_preliminary_profiles`, `ranked_subset` and the screening replay rule are unchanged. With no critic rounds, the output equals today's byte for byte. |
| `understanding/on_demand.py` | `investigate_paper(index, request, model, settings, *, strategy="on_demand")` uses the given strategy for its `StrategyStore`. The study is found in `job_studies`. | The default strategy is `on_demand`. The request ID and the result keys are unchanged. |
| `comparison/engine2_adapter.py` | `selected` comes from `job_studies`, for titles, records and scored versions. The `_Reader` reads results from `strategy IN ('on_demand','verification_on_demand')`. **`outside` and `discovery_sha` keep using `discovery.selected` only (F7).** `screening_sha` already covers only corpus studies. | For a corpus without critic documents, `input_digest` is identical to today's. |
| `acquisition/service.py` | `run_studies(studies, *, seconds, full_text_studies, full_text_target, limit=45)` contains the body of `run`, generalized. `run` calls it with `discovery.selected` and `limit=25`. | `run`'s behaviour, outcomes and the `admit(..., 25)` cap are unchanged. |

## Design notes

- `job_studies` raises the same `"... requires a completed discovery job"` errors as `_shortlist`.
- A critic study's ID must not collide with a shortlisted ID. EV-T05 guarantees this through EV-K. The registry checks it again and raises on a collision.
- The Engine 3 adapter's `ambiguous_partners(discovery)` stays shortlist-only. Critic ambiguity is recorded in the round outcome, not in the matrix (EV-K).
- On-demand results stored under `verification_on_demand` must pass the same `gate_on_demand` rules. Nothing is relaxed.

## Out of scope

The search, the selection and the ingestion flow (EV-T05, EV-T06).

## Done when

- [ ] Every case in [evaluation.md](evaluation.md) passes.
- [ ] **Every existing test passes unchanged.** The 450 tests are the backward-compatibility proof, and no existing test may be edited to make it pass.
- [ ] The digest check of T04-1 has been run on a copy of a real fast-path job database, if one is available, and the result is recorded.

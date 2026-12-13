# Engine 5 — Evidence Verification implementation plan

**Status:** Planned (2026-12-12) on branch `feature/engine-5`, which starts from `feature/engine-3` at `70d4692`. No code yet. Before reading this plan, read the [decision-first amendment](spec.md#decision-first-amendment-approved-2026-12-12) and the [planning review](spec.md#planning-review-2026-12-12) (EV-G to EV-N). The tasks are listed in [tasks.md](tasks.md). Each task has a `task.md` and an `evaluation.md` under [tasks/](tasks/).

## 1. What runs, end to end

```text
python -m research_gap.verification --database DB --session-id S --job-id J --storage DIR --vector-path DIR

load      read the stored DecisionResult + GapDiscoveryResult (read-only, 0 calls)        EV-T03
          no candidates -> empty VerificationResult, 0 calls                               EV-N
round r = 1..2, while active revisions and budget remain:
  plan      1 call   critic_plan: assess every active revision on the current snapshot     EV-T07
                     (may reject/refine, never retain) + 1 counter (+1 supporting) query
  search    0 calls  providers, critic journal, coverage per source                         EV-T05
  select    0 calls  dedupe vs existing studies (EV-K), <=10 new, <=45 total, round-robin    EV-T05
  screen    <=2      sentence-reference screening of the new abstracts (batches of 5)        EV-T06
  acquire   0 calls  admit (limit 45), full text for <=2 new studies, the rest from abstract EV-T06
  index     0 calls  local embeddings                                                       EV-T06
  rebuild   0 calls  new corpus_id -> Engine 3 snapshot                                     EV-T06
  check     <=4      <=2 on-demand checks (2 calls each) of the new full texts              EV-T09
  rebuild   0 calls  only if a check ran
  reassess  1 call   critic_reassess: a Decision for every active revision                  EV-T07/08
                     refine -> new revision (rechecked next round, or uncertain at the end)
finish    0 calls  every gap's latest revision has a Decision on final_corpus_id            EV-T08
```

There are at most 8 Luna calls per round and 16 in all. These are the provisional EV-C numbers, fixed in EV-T11. Every model call goes through `gaps/reasoner.structured_call` or the existing screening and on-demand code. All of them are reserved in SQLite before dispatch.

## 2. Reuse map (do not rebuild these)

| Need | Existing code | Change needed (task) |
| --- | --- | --- |
| Fast-path result | Ledger rows `decision/@decision/result-v2:*` and `gap_discovery/@gaps/result:*` | Read-only loader (EV-T03) |
| Structured, reserved, replayable call | `gaps/reasoner.structured_call` | None. Strategy `verification`, revision `verification-v1` |
| Evidence aliases for the model | `gaps/brief.build_brief`, `brief_payload`, `QUOTE_LADDER` | None. Scope the brief to the studies involved (EV-T07) |
| Universal-absence wording | `gaps/validator.UNIVERSAL_WORDING` | None |
| Providers and filters | `discovery/providers.py`, `ranking.eligibility`, `study_groups`, `doi_key`, `arxiv_key`, `author_key` | New `CriticSearchJournal` on `discovery_attempts` (EV-T05) |
| Ranking hits | `discovery/ranking.LocalEmbeddings` (local) | None |
| Screening | `understanding/preliminary._screen_batch`, `_payload_sentences` | Explicit study-list entry point, strategy `verification_screening` (EV-T06) |
| Acquisition | `AcquisitionService._acquire`, `_abstract_only`, `repository.admit(limit=45)` | `run_studies(...)` entry point (EV-T06) |
| Index | `rag/store.PassageIndex.index(outcome)` | None |
| Checks | `gaps/decide.run_checks`, `understanding/on_demand.investigate_paper` | `strategy=` parameter (EV-T04) |
| Engine 3 | `ComparisonEngine.run(repo, corpus_id, index_config_key)`, `load_comparison_input` | Use `job_studies` and read both on-demand strategies (EV-T04) |
| Pacing, quota stop | `understanding/strategy_model` (6 per 62 s, 5 in flight) | None |

## 3. New code layout

```text
src/research_gap/verification/
  __init__.py
  __main__.py        CLI: python -m research_gap.verification (EV-T09)
  contracts.py       limits, reply schemas, CriticDecision, RoundOutcome, VerificationResult (EV-T01)
  store.py           fast-path loader, ledger keys, call counter, elapsed clock, idempotent writes (EV-T03)
  registry.py        critic study registry + job_studies(repo) (EV-T04)
  search.py          CriticSearchJournal, query dispatch, coverage, dedupe, slot selection (EV-T05)
  ingest.py          screening of explicit studies, run_studies, index, rebuild (EV-T06)
  critic.py          critic_plan / critic_reassess payloads, calls, validation, tiers (EV-T07)
  reconciler.py      revision chain, decisions per corpus, early stop, finalize (EV-T08)
  workflow.py        the round controller and checks (EV-T09)
tests/verification/
  __init__.py
  fakes.py           scripted CriticModel, frozen providers, fake fetcher, fake clock, fake ranker
  test_contracts.py  (EV-T01)        test_dataset.py   (EV-T02)
  test_store.py      (EV-T03)        test_registry.py  (EV-T04)
  test_search.py     (EV-T05)        test_ingest.py    (EV-T06)
  test_critic.py     (EV-T07)        test_reconciler.py (EV-T08)
  test_workflow.py   (EV-T09)        test_replay.py    (EV-T10)
evaluation/datasets/engine5-critic-v1.json   frozen acceptance dataset (EV-T02)
```

Small changes outside the new folder (EV-L), each behind a backward-compatibility test:

- `understanding/preliminary.py`: `_shortlist` callers use `job_studies`, and `load_preliminary_profiles` merges critic screening. There is also a new `screen_studies(...)`.
- `understanding/on_demand.py`: `investigate_paper(..., strategy="on_demand")`, and the study is looked up through `job_studies`.
- `comparison/engine2_adapter.py`: it uses `job_studies` for titles and records and reads both on-demand strategies. Its `outside` list keeps using **only** the discovery shortlist (F7).
- `acquisition/service.py`: `run_studies(...)`. `run` keeps its behaviour and its limit of 25.

The `contracts.py` file, the `jobs/` package, the `pyproject.toml` file and the SQLite schema do **not** change. LangGraph is not used. The two rounds are a fixed loop, as in `gaps/runner.py`, and are easier to replay and test. This is a routine implementation choice. It replaces the earlier LangGraph proposal.

## 4. Data contracts (`verification/contracts.py`)

| Contract | Fields and invariants |
| --- | --- |
| `VerificationLimits` | `max_rounds=2`, `max_new_studies_per_round=10`, `max_total_studies=45`, `max_luna_calls=16`, `max_calls_per_round=8`, `max_screen_calls=2`, `max_checks_per_round=2`, `max_full_text_per_round=2`, `max_full_text_tries_per_round=4`, `max_queries_per_round=6`, `max_provider_calls_per_round=18`, `max_seconds=600`. Validation: `max_rounds ≤ 2`, `max_new_studies_per_round ≤ 10`, `max_total_studies ≤ 45`, and the per-round sums must fit in `max_calls_per_round`. |
| `CriticQuery` | `revision_id`, `side: "counter" \| "supporting"`, `terms` (≤ 240 characters, `discovery.contracts.Query` rules), `facet`. |
| `CriticItemReply` (strict) | `revision` (number), `outcome` (`retain`, `refine`, `reject`, `uncertain`, or `search` in a plan call only), `supporting` / `conflicting` aliases (≤ 8 each), `reason` (≤ 400), `refined_claim`, `refined_rationale`, `refined_question` (required exactly when the outcome is `refine`), `queries` (plan only: 1 counter and at most 1 supporting). |
| `CriticPlanReply`, `CriticReassessReply` (strict) | `items: tuple[CriticItemReply, ...]` (≤ 5). |
| `CriticDecision` | `decision: Decision` (the shared contract, unchanged), `gap_id`, `round_number` (0–2), `stage: "plan" \| "reassess" \| "finalize"`, `evidence_tier: "verified" \| "abstract" \| None`, `reason_codes` (for example `retain_without_counter_search`, `refined_without_recheck`, `budget_exhausted`, `search_outage`), `stops_search: bool`. |
| `RoundOutcome` | `round_number`, `queries` (tuple of `CriticQuery`), `coverage: dict[Source, Coverage]` (the discovery `Coverage`), `provider_calls`, `hits`, `existing_hits`, `ambiguous_hits`, `new_studies_attempted`, `new_studies_analyzed`, `full_text_studies`, `corpus_id_before`, `corpus_id_after`, `snapshot_id_after`, `checks` (tuple of `VerificationCheck`), `early_stopped_gap_ids`, `calls`, `seconds`. |
| `VerificationResult` | `session_id`, `job_id`, `gaps_key`, `starting_corpus_id`, `starting_snapshot_id`, `final_corpus_id`, `final_snapshot_id`, `revisions` (all, in creation order), `decisions` (all `CriticDecision`s, in order), `final` (gap ID → final `CriticDecision`), `rounds`, `status: "complete" \| "partial" \| "empty" \| "failed"`, `stop_reason`, `attempted_studies`, `analyzed_studies`, `remaining_study_slots`, `model`, `model_calls`, `input_tokens`, `output_tokens`, `unresolved_calls`, `provider_calls`, `elapsed_seconds`, `estimated_cost`. Validation: every gap has exactly one final decision, on `final_corpus_id`, attached to the gap's latest revision. Every revision with a `previous_revision_id` links to an earlier revision of the same gap. |

## 5. Ledger keys (strategy `verification`, EV-M)

| Document / operation | Content | Written |
| --- | --- | --- |
| `@verification` / `input` | gaps key, starting corpus and snapshot, revision IDs | Once, at start |
| `@verification` / `round:<r>:plan` | Validated plan (queries, pre-search decisions) | After the plan call |
| `@verification` / `round:<r>:selection` | Chosen new studies (`RankedStudy` + query provenance), existing and ambiguous hits | **Before** admission (write-ahead) |
| `@critic_studies` / `round:<r>` | The `RankedStudy` records of the critic registry | Same transaction as the selection |
| `@verification` / `round:<r>:checks` | Check requests | **Before** dispatch |
| `@verification` / `round:<r>:reassess` | Revisions and decisions of the round. Since EV-T12 it also holds the proposals and adjudications; since EV-T13 it holds `labels`, the label maps of the stage's critic and adjudicator calls (also on `round:<r>:plan`) | One transaction |
| `@verification` / `round:<r>:outcome` | `RoundOutcome`, the round's commit marker | At the round's end |
| `@verification` / `rules` | `{"version": "ev-t12" \| "ev-t13"}`: the run's adjudication rule set (EV-T13). It is absent in runs recorded before EV-T13; a run with round entries but no pin is `ev-t12` | Once, before round 1 opens (first write wins) |
| `@verification` / `clock:<stage>:<r>` | Stage duration (seconds) | At each stage commit |
| `@verification` / `result:<gaps key>` | `VerificationResult` | Last |

Call counter (F6): Engine 5 calls are all rows of the strategies `verification`, `verification_screening` and `verification_on_demand` for this job. Pending and unresolved rows count. Before any dispatch, `remaining = 16 − counted`. Each stage's own cap is `min(stage cap, remaining)`.

## 6. Failure handling

| Condition | Behaviour |
| --- | --- |
| Provider error, 429 or time-out | Bounded retry (`Limits.retries`, arXiv 10 s back-off). Coverage `partial`, `failed` or `unattempted` per source and round. The candidate stays `uncertain` unless other evidence decides it (EV-08). |
| All providers fail | No new studies are found. A retain cannot pass the EV-H(2) guard, so the gap's final decision is `uncertain` with `search_outage`. |
| Invalid critic reply | Bounded retry inside the call cap. If nothing usable remains, the affected revisions get `uncertain` (`critic_unavailable`). |
| An alias is unknown, cited on both sides, or outside the corpus | The item is rejected (EV-05). Its revision is `uncertain` with the reason code. Valid sibling items are kept. |
| Study cap or round cap reached | Admission stops. The round reconciles what was committed. Unresolved revisions get `uncertain` at the end. |
| Call cap, time cap, or quota or payment stop | No new dispatch. Finalize: each latest revision without a decision on the final corpus gets `uncertain` (`budget_exhausted`). |
| Crash anywhere | Re-run the same command. Committed stages replay from the ledger with zero calls. A pending call is counted as unresolved and is not re-sent blindly (it is retried within the cap). Admitted studies are re-admitted idempotently. |

Treat search results, abstracts, PDFs and critic replies as untrusted data. The critic model receives the idea, the revisions' claims, rationales and questions, study titles, and quoted evidence. The providers receive only the query terms and filters. Logs hold counts, coverage and reason codes, never keys or full texts.

## 7. Testing

Run everything offline with `unittest`. The tests use scripted critic replies, frozen provider pages, a fake fetcher, a fake ranker, a fake clock and temporary SQLite databases. Each task's `evaluation.md` lists its test cases, the exact command and the pass rule.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests -v                                   # full suite, before and after every task
.\.venv\Scripts\python -m unittest discover -s tests/verification -t tests -v              # Engine 5 only
```

Reserve 2048 output tokens per standard five-paper screening request in the targeted dashboard profile only. Preserve smaller explicit limits, original controls and replay settings.

Restore dispatch history before concurrent screening. Compact repeated quote context before giving up on a large decision. In interactive verification, bound plan retries and persist revision-specific fallback counter queries with the plan. Display assessment failures and actual search coverage.

# EV-T05 · Critic search and study-slot selection

**Depends on:** EV-T03, EV-T04 · **Requirements:** EV-01, EV-02 (filters), EV-03, EV-08, EV-09, EV-J, EV-K, F4, F5 · **Status:** Done (2026-12-12)

## Goal

Given one round's validated queries, search the providers with write-ahead reservations, record coverage honestly, separate existing studies from new ones by identity, and choose at most 10 new studies fairly.

## Inputs and outputs

- **Inputs:**
  - `round_number`;
  - `queries: tuple[CriticQuery, ...]` (from EV-T07);
  - the active revisions;
  - the stored `DiscoveryRequest` (EV-T03), used for the filters;
  - the provider adapters (`OpenAlex`, `Core`, `Arxiv`, or frozen test adapters);
  - a `Ranker`, a clock and `wait`;
  - `VerificationLimits`;
  - `job_studies(repo)`;
  - the attempted count from `study_attempts`.
- **Output:** `SearchRound`, which holds:
  - `attempts` (the `SearchAttempt`s);
  - `coverage: dict[Source, Coverage]`;
  - `provider_calls`;
  - `hits`, with per-study query provenance;
  - `existing` (hit → existing study ID);
  - `ambiguous`;
  - `selected: tuple[RankedStudy, ...]`, at most `min(10, 45 − attempted)`;
  - `selection_reason` per query, for example `no_new_hits`, `round_cap` or `global_cap`.

## Files

- New: `src/research_gap/verification/search.py`
- New: `tests/verification/test_search.py`, plus a `FrozenProvider` in `tests/verification/fakes.py`

## Design notes

1. **Journal (F5).** `CriticSearchJournal(repo, round)` writes to `discovery_attempts` with `operation = json(["critic", round, source, terms, cursor])` and `kind='provider'`.
   - It reserves before dispatch and settles with the `SearchAttempt` JSON, as `discovery.workflow._execute` does. A row with no payload after a crash is an interrupted attempt. It counts as a provider call and is retried once within the cap.
   - Its constructor does not require a running job.
   - Spacing comes from `Journal.available_at` logic (the last `started` per source), so critic searches respect the provider spacing (arXiv 3 s, CORE 6 s).
2. **Dispatch.** Use 1 page per provider per query, with `page_size` 25 and `Limits.retries` (default 1).
   - An arXiv 429 without `Retry-After` waits `ARXIV_BACKOFF` (10 s) when time allows.
   - A missing key or rejected credentials blocks that source for the round (`credential_error`).
   - The cap is `max_provider_calls_per_round` (18).
3. **Coverage.** Coverage is reported per source with the discovery rule (`complete`, `partial`, `failed`, `unattempted`), and also **per revision**. A revision counts as *counter-searched* only if at least one provider returned a page for its counter query. EV-T07's retain guard (EV-H 2) uses this.
4. **Eligibility.** Apply `ranking.eligibility(record, request)` (date, language, rankable text) to every record. Excluded records are counted, with their reasons.
5. **Grouping and identity (EV-K, F4).**
   - Group the hits with `study_groups`.
   - Build an identity index over `job_studies(repo)`: version IDs, `doi_key`, `arxiv_key`, and the normalized title together with `author_key`.
   - A group that matches an existing study is an *existing hit*. It uses no slot, but its query provenance is kept: EV-T07 may cite that study's existing evidence.
   - A title-only match is a new study, also listed in `ambiguous`. Never merge it.
6. **Selection.**
   - Score the new groups with the ranker against `revision.claim + " " + revision.question` of the revision whose query found them.
   - Pick round-robin across active revisions, in the order of the plan. Within a revision, counter-query hits come first, then by score, then by study ID.
   - Stop at `min(max_new_studies_per_round, 45 − attempted)`.
   - Build `RankedStudy` records with `rank` continuing after the highest rank in `job_studies`.
7. **Write-ahead.** Store the selection (`round:<r>:selection`) and register the studies (EV-T04) in one `put_many`, **before** any admission. On replay, the stored selection is returned without searching or ranking again.

## Out of scope

Admission, screening and acquisition (EV-T06). Planning the queries (EV-T07).

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [x] `evaluation.md` and `tasks.md` are updated.

**As built.**
- `CriticSearch(repo, ledger, request, providers, ranker, limits, *, clock, wait).run(round, queries, revisions, *, seconds) -> SearchRound`. The result is stored as `@verification / round:<r>:selection`, in one `put_many` with the registry entry (`@critic_studies / round:<r>`).
- Searches run one query at a time across the providers, one page each. Identical terms from two revisions share one search, and its hits count for both. Spacing, retries, the arXiv 10 s back-off and the 18-call cap follow the discovery rules. The cap counts this round's `["critic", r, ...]` rows, interrupted rows included.
- What a provider receives: the stored date and language filters, page size 25, and the query terms in place of the idea text. Neither the idea nor a gap claim can reach a provider.
- CORE without a key is blocked before dispatch, so it uses no reservation (`unattempted` / `credential_error`).
- `SearchRound` also records `counter_searched` and `searched` (revision IDs whose counter query, or any query, got a page), `attempted_before` and `slots`. EV-T07 uses `counter_searched` for the retain guard.
- A hit group that matches two existing studies is excluded (`matches_several_existing_studies`) and never merged. A group with a positive ranker score only is selectable (`no_positive_relevance`, as in discovery).
- `selection_reason` per `revision_id:side`: `selected`, `no_new_hits`, `no_provider_page`, or `round_cap` / `global_cap` when some of the query's new hits did not fit.

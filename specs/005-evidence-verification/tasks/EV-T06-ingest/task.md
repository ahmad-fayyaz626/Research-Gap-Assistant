# EV-T06 · Ingestion of critic studies

**Depends on:** EV-T04, EV-T05 · **Requirements:** EV-03, EV-04 (corpus advance and rebuild), EV-D, EV-I (screen calls), EV-09 · **Status:** Done (2026-12-12)

## Goal

Send one round's selected new studies through the **same** steps as the fast path. The steps are sentence-reference screening, admission and selective full text, local indexing, and an Engine 3 rebuild on the new corpus. No step may be bypassed: an unscreened or unindexed snippet never becomes evidence.

## Inputs and outputs

- **Inputs:** `round_number`, the stored selection (EV-T05), the model, `settings`, `AcquisitionService`, `PassageIndex`, `index_config_key`, `VerificationLimits` and the call budget left (from `ledger.calls_used()`).
- **Output:** `IngestRound`, which holds:
  - `screened` and `unscreened` (with reasons);
  - `admitted`;
  - `cap_reached`;
  - `outcomes` (`AcquisitionOutcome`);
  - `full_text` (study IDs);
  - `indexed`;
  - `corpus_id_before` and `corpus_id_after`;
  - `snapshot` and `data` (the Engine 3 snapshot and `ComparisonInput`);
  - `screen_calls` and `seconds`.

## Files

- New: `src/research_gap/verification/ingest.py`
- Edit: `understanding/preliminary.py`. Add `screen_studies(repo, model, settings, studies, *, strategy="verification_screening", document="@screening:round<r>")`. It reuses `_payload_sentences` and `_screen_batch`, uses batches of 5, sends up to `model.burst` batches concurrently, and stores `result:round<r>`.
- Edit: none beyond EV-T04 (`run_studies` was already added there).
- New: `tests/verification/test_ingest.py`

## Design notes

1. **Screen.**
   - Studies with no abstract get `no_abstract` and no call.
   - The call cap is `min(max_screen_calls, remaining)`.
   - Batches that do not fit go to `unscreened` with `screening_budget`.
   - The configuration is `stable_key("critic-screening-v1", model.identity, settings)`: one per job, the same for both rounds.
   - Replay returns the stored round result with zero calls.
2. **Acquire.**
   - Full-text tries go, in order, to the selected studies that have an open PDF location (`_pdf_locations`). Counter-query studies come first, then the selection order.
   - At most `max_full_text_tries_per_round` (4) are tried, until `max_full_text_per_round` (2) full texts exist. The other studies are committed from their abstract (`full_text_not_requested`).
   - `run_studies(..., limit=45)`.
   - The exact-version rule holds: a PDF is attached only to the version it came from.
   - An acquisition time limit or an incomplete batch raises `"acquisition incomplete; resume the same job"`, as in the fast path.
3. **Index.** `index.index(outcome)` for each new outcome, under `worker_slot`.
4. **Rebuild.**
   - If the corpus changed, `ComparisonEngine().run(repo, corpus_after, index_config_key)` builds the snapshot, followed by `load_comparison_input`.
   - If nothing was committed (every study was already present on replay, or the outage case), the corpus and snapshot are unchanged.
   - The stored `GapDiscoveryResult` and the fast-path pin are never touched.
5. **Counts.**
   - `attempted` comes from `study_attempts` and includes failed fetches.
   - *Analysed* means the new study has at least one `abstract_stated` or verified cell in the new snapshot (architecture definition).
   - Both counts are reported separately.

## Out of scope

The checks (EV-T09). Re-reading old abstract-only studies (needs the `source_documents` migration; not Engine 5).

## Done when

- [x] Every case in [evaluation.md](evaluation.md) passes, and so does the full suite.
- [x] `evaluation.md` and `tasks.md` are updated.

**As built.**
- `screen_studies(repo, model, settings, studies, *, round_number, max_calls, remaining_calls, strategy="verification_screening")`.
  - The configuration is `stable_key("critic-screening-v1", model.identity, settings)`.
  - Calls are stored under document `@screening:round<r>`. For this, `_screen_batch` gained a `document` keyword, with the default `@screening`, so the fast path is unchanged.
  - The round may use `min(max_calls, its own earlier calls + remaining_calls)` calls, and pending and unresolved rows count. Batches with a settled reply replay first, at no cost. The other batches are dispatched in order while calls remain, and the rest become `unresolved` / `screening_budget`.
  - The store's time window is not shortened to 300 s, unlike fast-path screening. Round 2 may start more than 300 s after round 1.
- `ingest_round(...) -> Ingested(round: IngestRound, snapshot, data)`.
  - Full-text tries: counter-query studies first, then the selection order, limited to studies with an open PDF location, at most 4 tries, with a target of 2 full texts.
  - The corpus after a round is the corpus of every committed document of the job. `run_studies` is called without an exclusion.
  - `full_text` lists only parsed full texts. `analysed` lists admitted studies with an `abstract_stated` or factual cell in the new snapshot.
- The test harness (`tests/verification/harness.py`) indexes new documents under the job's own index key (`PinnedEncoder`), so Engine 3 sees them.
- **Fixed after the live probe (EV-T11, 2026-12-12).** `IngestRound.full_text` (reported as `RoundOutcome.full_text_studies`) counted only `parsing == "parsed"`. In the probe, all 4 full texts parsed `partial`, so the round reported 0 full texts while its checks read 2 of them. It now uses `readable_full_text`: `full_text` availability with `parsed` or `partial` parsing, the rule `gaps/decide.py full_text_version` applies (T06-15).

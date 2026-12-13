# Decision-first fast path — verification

Live-provider measurements are recorded separately from offline tests and controlled experiments.

## Checklist

- [x] DF-T0 concurrency and reply-format measurement (live)
- [x] DF-T1 documents updated
- [x] DF-T2 Engine 2 offline tests
- [x] DF-T3 Engine 3 offline tests and `-v2` evaluation gates
- [x] DF-T4 Engine 4 offline tests
- [x] DF-T5 live acceptance run within budget (run 3, 2026-12-11: 167.5 s from discovery to decision, 5 Luna calls)

## Run log

### 2026-12-11 · DF-T0 · Live measurement (provider demonstration, not an experiment)

- **Input.** The 24 abstracts of live job `dff102cbd6414959878f8b442587f49e` (public test topic; one of the 25 studies had no abstract), read from a backup copy of its database. Route `chatgpt/gpt-6-luna`, included plan, `output_tokens` 4000.
- **Procedure.** A scratch probe sent five sentence-reference batches at once, waited until 63 s had passed since the first dispatch, then sent the same five batches in the current quote-copy format at once. Ten calls in total, never more than five in a rolling 62 s.
- **Result.**
  - All ten calls finished with `stop`; no rate-limit or quota error.
  - Wall time 34.3 s (sentence references) and 35.1 s (quote copy), against 230.8 s for sequential screening of the same job earlier the same day.
  - Mean output tokens 1,159 against 1,512; mean call time 26.4 s against 31.0 s.
  - Observations kept: 83 fields and 18 principal results against 62 and 18.
  - Rejected: 10 references to non-adjacent sentences and 2 numbers absent from the cited sentences, against 3 rejected quotes.
- **Consequences for the design.** Concurrency is the main time saving. Sentence references are kept for exact provenance and coverage; a span of up to three consecutive sentences is allowed so that a first and third sentence citation is quoted as one exact contiguous span.
- **Limitation.** One run of ten calls. Correctness of the extracted values was not labelled.

### 2026-12-11 · DF-T2 · Engine 2 (offline)

- **Changed.**
  - `understanding/preliminary.py`: `abstract_sentences`, `screening_v3` reply contracts and interpretation, `ranked_subset`, `run_preliminary_profiles(..., sentence_references, limit)` with concurrent batches, `PreliminaryRun.unscreened_study_ids`.
  - `understanding/strategy_model.py`: `burst` (1–5) with a pacing lock, and a per-call `ceiling`.
  - `acquisition/service.py`: `run(..., full_text_studies, full_text_target)` and `full_text_not_requested`.
- **Not changed.** `StrategySettings` and the shared `contracts.py`. Configuration keys of existing runs are unaffected.
- **Commands.**

  ~~~powershell
  $env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
  .venv\Scripts\python -m unittest test_decision_first_engine2 test_understanding
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m unittest discover -s tests
  ~~~

- **Results.**
  - New file `tests/test_decision_first_engine2.py`: 10 tests pass.
    - Sentence offsets are exact.
    - Out-of-range, over-long and number-mismatched references are withheld with reasons.
    - Only the 7 top-ranked of 9 studies are screened, in 2 batches proven to be in flight together.
    - Replay makes no call, including with a different subset size.
    - A job with a `screening_v2` run keeps replaying it.
    - A 429 stops further dispatch and every paper keeps the quota reason.
    - With a simulated clock, burst 5 sends five calls at once, the sixth at 51.7 s, and never more than six in any 62 s.
    - Burst 1 keeps the existing 10.3 s spacing.
    - Selective acquisition downloads only the first listed study with a PDF until the target is met; replay makes no request.
  - `test_understanding`: 11 existing tests pass unchanged.
  - Full suite: 406 tests, 2 errors (the two known `discovery.test_omniroute` subtests), 4 skipped.

### 2026-12-11 · DF-T3 · Engine 3 abstract tier (offline)

- **Changed.**
  - `comparison/contracts.py`: `abstract_stated` status, `GraphEdge.tier`, `abstract_claim_id`.
  - `matrix.py` (`matrix-v2`): `abstract_observations` and `_abstract_cell`. A verified claim outranks the abstract statement, which outranks unknown states.
  - `graph.py` (`graph-v2`): `make_abstract_edge`. Abstract edges are excluded from support counts.
  - `invariants.py`: INV-11 re-derives abstract cells and edges from the input.
  - `engine.py`: `comparison-v2`. The configuration digest changes.
  - Harness `engine3-evaluation-v2`: abstract-evidence tokens, edge tier, and scenarios `-v2`.
- **Dataset.** New frozen `evaluation/datasets/engine3-scenarios-v2.json`, derived from `-v1`, which is unchanged.
  - `sc12` now expects an `abstract_stated` problem cell, one abstract edge and two gap checks.
  - New `sc24-abstract-tier`.
  - The dataset records that its expectations were derived by hand from decision G in the same change as the code, so the freeze is not independent of the implementation.
- **Commands.**

  ~~~powershell
  $env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
  .venv\Scripts\python -m unittest discover -s tests/comparison -t tests
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m research_gap.comparison_evaluation --suite fixtures --output evaluation/results/engine3-fixture-evaluation.json
  ~~~

- **Results.**
  - Engine 3 tests: 268 pass, including 4 new in `tests/comparison/test_abstract_tier.py`.
    - The abstract statement is shown but never counted or labelled, and creates no conflict.
    - Abstract evidence aggregates to at most `tentative`.
    - The contracts reject an abstract cell or edge that carries a fact.
    - INV-11 catches a hidden statement, a dropped edge and an invented edge.
  - Fixture evaluation: all 17 gates pass on 32 cases (24 scenarios, 17 direct, 15 seeded), including gap checks 20/20.
  - The results file was regenerated on an uncommitted working tree (`working_tree_clean: false`). Regenerate it after the commit.

### 2026-12-11 · DF-T3 follow-up · Scenario renamed

- The new scenario was renamed from `sc21-abstract-tier` to `sc24-abstract-tier` because `sc21-alias-and-distinct-models` already exists.
- The dataset is uncommitted and still being frozen in this change, so it was renamed in place.
- The fixture results were regenerated: all 17 gates pass.

### 2026-12-11 · DF-T4 and DF-T5 (offline) · Engine 4 and the runner

- **Code.** New `src/research_gap/gaps/` modules: `contracts.py`, `brief.py`, `reasoner.py`, `validator.py`, `decide.py`, `runner.py` and `__main__.py`. In `understanding/strategy_store.py` the strategy type hint now includes `decision`.
- **Storage.** No new table and no schema change. The decision uses the existing Engine 2 ledger (`engine2_strategy_runs`, `engine2_strategy_calls` and `engine2_strategy_plans`) under strategy `decision`.
- **Commands.**

  ~~~powershell
  $env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
  .venv\Scripts\python -m unittest tests.test_decision_first_engine4 -v
  .venv\Scripts\python -m unittest discover -s tests
  $env:PYTHONPATH = (Resolve-Path src).Path
  .venv\Scripts\python -m research_gap.gaps --help
  ~~~

- **Results.**
  - `tests/test_decision_first_engine4.py`: all 14 tests pass.
    - **Validator.** Seven seeded bad proposals are each rejected with their reason:
      - no counterexample;
      - a counterexample study that was not examined;
      - a missing facet;
      - an unknown alias;
      - another study's evidence;
      - universal-absence wording;
      - an unknown candidate alias.
    - **Partial repairs.** Defects in an otherwise valid reply are recorded and repaired conservatively:
      - an unsupported `author_reported` is downgraded;
      - a check on an uncited study is dropped.
    - **Verdict rules.**
      - *Not novel* stays `abstract` unless every cited record is verified or a fully supported on-demand check confirms it.
      - A gap is `established` only with two studies whose `verified_basis` is the candidate's own evidence. A borrowed basis is marked `verified_for_another_question` and stays tentative.
      - If every contributor is rejected, the result is `insufficient_evidence`.
    - **Seeded end to end on `sc24`.**
      - The brief carries no raw evidence identifiers.
      - A *not novel* verdict is verified by one check on the acquired full text (decision 1 call, verification 2 calls).
      - Replay returns an identical result with zero model calls and zero checks.
      - Invalid replies are retried within the bound and end as `insufficient_evidence`.
      - Checks skip studies without full text and stop at the 8-call budget.
    - **Runner.**
      - Screening uses `limit=12` with sentence references.
      - PDF tries follow rank: the top 6, target 3.
      - Progress is reported in stage order, and stage usage is prepended.
      - Bounds are validated.
  - Full suite: 424 tests ran, with 2 errors and 4 skipped. Both errors are the known `discovery.test_omniroute` dotenv tests, which fail because of this machine's `.env`; they are unrelated to this change.
  - `python -m research_gap.gaps --help` runs without any model call.
- **Limitations.**
  - The live acceptance run (DF-T5) has not run. It needs the owner's approval, a public topic and a completed discovery job.
  - A *gap established* verdict also needs the handoff validation of the scored version. In the fast path, the scored version has only screening fields unless Strategy C profiled it, so most gaps will be `gap_tentative`. This is intended: it is the conservative reading of the architecture rule.
  - The decisive full-text studies are chosen by rank before the decision. An abstract-only commit cannot be upgraded later in the same job.

### 2026-12-11 · Live run · Discovery through Engine 3

These are live-provider demonstrations, not controlled experiments.

- **Setup.**
  - Topic (public): "Early-exit neural networks for low-latency inference on edge devices", from 2020, English.
  - The same topic as the earlier comprehensive live job, so the two can be compared.
  - Route: included `chatgpt/gpt-6-luna` through OmniRoute 3.8.55.
  - Runner: `python -m research_gap.gaps ... --through compare`. No decision call was made.
- **Run 1** (database `.local/live-df-2026-12-11`):
  - Times: Engine 1 82.2 s; fast path 198.0 s (screen 19.4, acquire 92.2, index 77.2, compare 3.1).
  - **Finding 1 — top-12 slots wasted.** 4 of the top 12 slots went to an abstract-less record (rank 1) and to 3 duplicates that Engine 1 did not link by identifier: CORE copies of arXiv and DOI studies with the same title and authors. Across the shortlist, 5 of 25 entries are such duplicates.
  - **Finding 2 — slow, empty layout re-parse.** 80 of the 92 acquisition seconds were the layout re-parse (8 pages per PDF, 4–9 s each). It added 0 characters to either PDF and hit the 45 s budget.
  - **Finding 3 — tries spent on studies with no PDF.** 3 of the 6 full-text tries went to studies with no open PDF location.
  - **Finding 4 — cold start in indexing.** On a database copy, indexing takes 39.7 s: 15.6 s model load and about 9 s per PDF. The live stage took 77 s, so the rest is cold start.
- **Fixes.**
  - Screening subset rule (DF-01).
  - PDF tries only for studies that have an open PDF location (DF-04).
  - `fallback_pages=0` in the fast path (`--fallback-pages`).
  - The embedding model is loaded in a background thread during screening and acquisition.
  - Tests:
    - `tests/test_decision_first_engine2.py::ScreeningSubsetTests` covers the subset rule;
    - `RunnerTests` covers the PDF-try filter and the warm-up.
- **Run 2** (database `.local/live-df2-2026-12-11`, a new job after the fixes):
  - **Times.** Engine 1 41.0 s. Fast path 87.9 s: screen 23.3 s, acquire 13.1 s, index 41.3 s, compare 1.6 s, plus about 8 s of process start. **Discovery to Engine 3 snapshot: 128.9 s.**
  - **Luna.** 3 screening calls in flight together (19.7, 8.9 and 23.0 s each). 4,747 input tokens and 2,381 output tokens. No 429 errors.
  - **Screening.**
    - 12 distinct studies.
    - 39 of 72 fields stated: problem 10, methods 12, findings 12, datasets 2, metrics 3.
    - 1 observation withheld (`invalid_sentence_reference`, fail-closed).
    - 0 quote mismatches when quotes are re-checked against the abstracts.
    - Principal result stated for 11 of 12 studies.
    - A manual read of all 39 values found them faithful to their quotes, including every number.
  - **Acquisition.**
    - 6 tries, 2 full texts.
    - The other 4 tries were HTTP 403 from the publishers.
    - Native parsing took about 1 s per unit, versus about 40 s per PDF before.
  - **Engine 3.**
    - 25 rows: 39 `abstract_stated`, 105 `insufficient_evidence` and 6 `unavailable` cells.
    - Every stated screening field became exactly one abstract cell and one abstract edge (39 of 39).
    - 0 support counts, labels and conflicts, as designed for the abstract tier.
    - The snapshot committed with every invariant passing.
  - Full offline suite: 425 tests ran, with the 2 known `discovery.test_omniroute` dotenv errors and 4 skipped.
- **Comparison.** On the same topic before the redesign:
  - screening took 230.8 s (25 studies, one call at a time);
  - the index stage took 370 s;
  - comprehensive verification was stopped at 165 calls after 34 minutes.
- **Remaining limitations.**
  - The full-text target of 3 was missed in both runs (2 found), because 4 publishers returned 403. The 6-try cap is the approved bound.
  - Engine 1 still shortlists unlinked duplicates (an identity-policy change that needs owner approval).
  - Unscreened rows are labelled `screening_not_run`, which is true but does not say that screening skipped them by selection.
  - Indexing is CPU-bound: the cold model load plus about 9 s per PDF.
  - The abstract tier gives Engine 3 no cross-study counts: support counts need verified claims.

### 2026-12-11 · Fixes for every open problem, and live run 3 (acceptance)

The owner asked to fix every open problem and approved these changes:

- amend RD-05 to merge exact title-and-author matches;
- use the CORE API for CORE PDFs;
- keep the 6-try PDF cap.

**Fixes.**

| Engine | Problem | Fix | Test |
| --- | --- | --- | --- |
| 1 | CORE copies of arXiv and DOI papers took 5 of 25 shortlist slots | `study_groups` merges versions with an identical normalized title and an identical set of author surnames, unless DOIs or arXiv IDs conflict. Every other title match is still only flagged (RD-05 amended). | `tests/discovery/test_ranking.py` (other authors, missing authors and a conflicting arXiv ID stay separate; input order does not matter) |
| Acquisition | Every `core.ac.uk/download` link returned HTTP 403 | With `CORE_API_KEY`, read `api.core.ac.uk/v3/outputs/<id>/download`. The key goes only to that HTTPS host. CORE answers arXiv-sourced outputs with an HTTP redirect to the arXiv abstract page, so the canonical `https://arxiv.org/pdf/<id>` is followed, keyless. Every other downgrade stays blocked. | `tests/test_acquisition.py` (key scope, the redirect without the key, the arXiv mapping, other downgrades blocked) |
| 3 | `ambiguous_with` was always empty on live data. Engine 1 stores version-ID pairs; the adapter compared them with study IDs, and the test seed used study IDs, which hid the bug. | `ambiguous_partners` maps both forms to shortlisted study IDs | `tests/comparison/test_abstract_tier.py::LiveDataRegressionTests` |
| 2/3 | Studies left out of the screening subset were labelled `screening_not_run` | New version screening status `not_selected` and reason `not_selected_for_screening` in the Engine 3 matrix and the Engine 2 handoff | `LiveDataRegressionTests` |
| 4 | The verification stage reported 0 tokens | Tokens are taken from the ledger (`on_demand`) before and after the checks | Engine 4 suite |
| Tests | The 2 `discovery.test_omniroute` errors | The test cleared every environment variable, so OpenSSL on Windows could not create a context. It now keeps `SYSTEMROOT`, `WINDIR`, `TEMP` and `TMP` (no credentials). | `tests/discovery/test_omniroute.py` |

**Run 3** (database `.local/live-df3-2026-12-11`, new job, same public topic, `--through decide`). These are live-provider demonstrations, not controlled experiments.

- **Engine 1.** 46.8 s, 1 Luna call. 0 duplicate titles on the shortlist (5 before). 8 studies now carry more than one version, and 3 ambiguous pairs stay flagged.
- **Fast path.** 120.7 s in total:
  - screen 28.4 s (3 calls in flight together);
  - acquire 29.3 s, **3 of 3 full texts**: one is the arXiv PDF that the merge made available, and 4 attempts were needed;
  - index 37.8 s;
  - compare 1.1 s;
  - decision 8.75 s (1 call; 4,630 input and 362 output tokens);
  - verification 9.5 s (1 call).
- **Total.** **167.5 s from discovery to decision, 5 Luna calls** in the fast path, plus 1 in Engine 1. The target was about 5 minutes and at most 15 calls.
- **Decision.** `not_novel` at the `abstract` tier. The counterexample is "Towards Edge Computing Using Early-Exit Convolutional Neural Networks", which matches the purpose, mechanism and evaluation, citing three abstract statements.
  - Its full-text check found the measurement details, but Engine 2's guard kept them `evidence_found_unverified` (`uncited_claim_terms`).
  - So the tier correctly stays `abstract`. Nothing was rejected.
- **Replay.** Re-running the same command took 30.6 s. The ledger held 5 calls before and 5 after (zero new calls), and the verdict and counterexample were identical.
- **CORE route, live.** Three CORE outputs that previously returned 403 (530230895, 618079184 and 587768131) now download as PDFs through CORE's API and its arXiv redirect: 2.6 MB, 0.5 MB and 2.1 MB, in 2–5 s each.
- **Regression.**
  - Full offline suite: 429 tests pass, 4 skipped, no errors.
  - Engine 3 fixture evaluation: all 17 gates pass on 32 cases.

**Remaining limitations.**

- `gap_established` needs handoff-validated verified claims, so in the fast path most gaps will be `gap_tentative`.
- A broad topic, as in this run, is expected to come out `not_novel`. A specific idea is needed to exercise gap candidates live.
- CORE outputs that are not arXiv-sourced have not been observed live yet.
- Indexing is CPU-bound (about 38 s).

### 2026-12-11 · Live run 4 (full pipeline, committed code at 4094c0f)

These are live-provider demonstrations, not controlled experiments.

- **Setup.** New database `.local/live-df4-2026-12-11`, same public topic ("Early-exit neural networks for low-latency inference on edge devices", from 2020, English).
- **Commands.**

  ```powershell
  .venv\Scripts\python -m research_gap.jobs.worker --database "$D/jobs.sqlite3" --discover --once
  .venv\Scripts\python -m research_gap.gaps --database "$D/jobs.sqlite3" --session-id <s> --job-id <j> --storage "$D/sources" --vector-path "$D/vectors" --through decide
  ```

- **Engine 1.** 45.4 s; 5 provider calls and 1 Luna call (489 tokens).
  - 75 records pooled, 61 studies resolved, 25 shortlisted; target met.
  - 8 multi-version studies, 0 duplicate titles, 3 ambiguous pairs flagged.
- **Screening.** 26.7 s, 3 Luna calls.
  - 12 studies screened, 38 of 72 fields stated, 0 quote mismatches.
  - 1 sentence reference withheld (`invalid_sentence_reference`).
- **Acquisition.** 34.6 s. 3 of 3 full texts from 5 attempts; one HTTP 502 and one HTTP 403 were each recovered from another location.
- **Index.** 29.7 s.
- **Engine 3 compare.** 0.8 s.
  - 25 rows: 37 `abstract_stated` cells and 37 abstract-tier edges.
  - 72 cells `not_selected_for_screening`; 0 handoff discrepancies.
- **Decision.** 11.0 s; 1 call (4,447 input and 484 output tokens).
- **Verification.** 30.4 s; 2 calls (4,731 input and 1,363 output tokens).
- **Total.** **183.9 s from discovery to decision; 7 Luna calls** (6 in the fast path, within the 15-call cap).
- **Verdict.** `not_novel`, tier **`verified`**.
  - Counterexample: "Early-Exit DNN Inference on HMPSoCs". It matches the purpose, mechanism and evaluation.
  - Its targeted full-text check on `methods` was `verified` and `fully_supported`, with three quotes from pages 2–3.
  - The final snapshot carries 1 `supported` cell and 1 verified edge.
- **Observation.** The model's free-text `rationale` still says "abstract-tier evidence" because it was written before verification. The deterministic `evidence_tier` field (`verified`) is the authority.

### 2026-12-11 · Live run 5 (a specific user idea, full pipeline)

These are live-provider demonstrations, not controlled experiments.

- **Setup.** New database `.local/live-df5-2026-12-11`. The idea: "Battery-aware early-exit neural networks that adapt their exit thresholds to the remaining battery energy of IoT devices" (from 2020, English). Same commands as run 4.
- **Engine 1.** 54.5 s; 10 provider calls and 1 Luna call (507 tokens).
  - 106 records pooled, 98 studies resolved, 25 shortlisted; target met.
  - 3 multi-version studies; 1 ambiguous pair flagged.
- **Screening.** 28.9 s; 3 calls.
  - 12 studies screened, 39 of 72 fields stated, 0 quote mismatches.
  - 2 sentence references withheld.
- **Acquisition.** 26.4 s. 2 of 3 full texts: 6 studies tried with 9 attempts, 7 of which returned HTTP 403.
  - Wiley and ACM refuse automated downloads.
  - For CORE outputs that do not come from arXiv, the CORE API redirects to `core.ac.uk/download`, which also returns 403. This was first observed here.
  - One study's 4 CORE versions shared one link, which was tried 4 times. **Fixed:** a study now tries each distinct link once; covered by `test_a_link_shared_by_several_versions_is_tried_once`.
- **Index.** 35.9 s.
- **Engine 3 compare.** 1.1 s. 39 `abstract_stated` cells and 39 abstract-tier edges; 0 handoff discrepancies.
- **Decision.** 14.8 s, 1 call.
- **Total.** **166.1 s from discovery to decision; 5 Luna calls.**
- **Verdict.** `not_novel`, tier **`abstract`**.
  - Counterexample: "Sustainable Edge Intelligence Through Energy-Aware Early Exiting" (energy-adaptive per-sample early exiting on a rechargeable, energy-harvesting edge device).
  - The full-text check was `skipped` (`no_indexed_full_text`). The model's own rationale says the abstract does not establish that the policy adapts thresholds to the remaining battery energy.
- **Why the decisive study had no full text.**
  - Its only version is OpenAlex's published-version record. That record carries arXiv 2305.14094 and lists the arXiv PDF among its locations, but the PDF is not a published-version open-access location.
  - DF-04 therefore never tried it. Attaching a preprint PDF to the published version would misattribute the document version, so changing this needs an owner decision.
- **Offline suite after the fix.** 430 tests pass, 4 skipped.

### 2026-12-11 · Live runs 6 to 9 (literature gaps, RD-12, same idea as run 5)

These are live-provider demonstrations, not controlled experiments. Each run used a new database `.local/live-dfN-2026-12-11`, the run 5 idea and the run 4 commands.

| Run | Total | Luna calls (screen, decision, checks, gaps) | Full text | Verdict | Literature gaps |
| --- | --- | --- | --- | --- | --- |
| 6 | 174.2 s | 4, 1, 0, 1 | 1 of 3 | `gap_tentative`, abstract | 0: one bogus signal from "The abstract states no explicit limitations." |
| 7 | 219.2 s | 3, 1, 0, 4 | 1 of 3 | `gap_tentative`, abstract | 0: the support call lacked the cut-off quote sentence |
| 8 | 243.3 s | 3, 1, 3, 8 | 3 of 3 | `gap_tentative`, abstract | **2 supported, author-reported gaps** |
| 9 | 280.0 s | 4, 1, 7, 2 | 3 of 3 | `gap_tentative`, abstract | 0: no call left for reads; the one proposal was correctly rejected |

- **RD-12.** Runs 6 and 7: the arXiv lookup timed out (run 7: HTTP 429). Runs 8 and 9: one request found all 9 IDs, and the decisive studies' arXiv PDFs (2305.14094, 2004.11293) were downloaded.
- **Run 8 gaps** (both `author_reported`, `tentative`, verified tier, single-study):
  1. The battery-aware early-exit study derives a threshold policy for a single exit and states that multiple exits are future work. Question: how should thresholds be set as a function of remaining battery energy when there are multiple exits?
  2. ATM-Net names dynamic precision adjustment and dataset-specific exit optimisation as future work. Question: does jointly adapting exit thresholds and precision to battery energy improve the accuracy–energy trade-off?
- **Run 9 verdict.** Candidate: energy availability already guides early exits, but adapting thresholds to remaining battery energy on battery-powered devices is not established. One check verified (`fully_supported`) that "the optimal EE policy has a threshold structure" for a given energy setting; one was partly supported; one study had no full text.
- **Replay.** Run 8's replay made 10 new calls: verified on-demand answers joined the Engine 3 input, so a fresh snapshot differed and the decision was keyed afresh. **Fixed:** the runner pins its first snapshot per corpus (`fast_path` ledger plan) and reuses the stored snapshots. Run 9's replay: 0 new calls (14 before and after), identical verdict, candidates and gaps.
- **Deferred: fetching the decisive paper's PDF after the decision.** `source_documents` has one document per study (primary key session, job, study). Turning a committed abstract document into full text would change a committed corpus snapshot. This needs a shared SQLite migration and an owner decision. RD-12 already obtains these PDFs at acquisition time in runs 8 and 9.
- **Open.** The gaps stage only uses calls the decision leaves under the 15-call cap. When the checks use 7 to 8 calls (run 9), no limitation read is possible.
- **Offline suite.** 447 tests pass, 4 skipped.

### 2026-12-12 · Gap call reserve, decision brief fit, live runs 10–12

These are live-provider demonstrations, not controlled experiments. Same public idea as runs 5–9 ("Battery-aware early-exit neural networks that adapt their exit thresholds to the remaining battery energy of IoT devices", from 2020, English), each in a new database.

- **Budget change (owner delegated the choice, 2026-12-11).** Fast-path cap 15 → **18** Luna calls; decision checks 8 → **6**, and never into **8 calls reserved for gaps** (`GAP_RESERVE`). Basis: Luna averaged 12.5 s per call in runs 8–9 (3–34 s, 39 calls); run 8 found 2 gaps with 8 gap calls, run 9 none with 2. Worst case adds about 40 s.
- **Decision brief fit (DF-06).** When the request would exceed the context, quotes are cut at 250, then 150 characters; every item keeps its value and alias. A brief that fits keeps the 400 cut, so stored decisions replay unchanged.
- **Commands.**

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest tests.test_decision_first_engine4 tests.test_gap_discovery
.venv\Scripts\python -m unittest discover -s tests
# per run: submit the idea (SubmitResearch), then
.venv\Scripts\python -m research_gap.jobs.worker --database "$D/jobs.sqlite3" --discover --once
.venv\Scripts\python -m research_gap.gaps --database "$D/jobs.sqlite3" --session-id <s> --job-id <j> --storage "$D/sources" --vector-path "$D/vectors" --through decide
```

- **Tests.** `test_checks_never_spend_the_calls_kept_for_gaps` (a budget of 3 gives the check 2 calls; a budget of 2 skips it as `verification_budget`, abstract tier); the runner test now expects `call_budget=7` and 14 gap calls after 3 screening and 1 decision call; `test_quotes_are_shortened_only_as_far_as_needed_to_fit_the_context`. 28 Engine 4 and gap tests pass; full suite 449 tests, 4 skipped, no failures.

| Run | Database | Total | Luna calls (screen, decision, checks, gaps) | arXiv lookup | Full text | Verdict | Gaps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | `.local/live-df10-2026-12-11` | not recorded (timer failed); fast-path stages 107 s | 4, 1, 0, 2 | failed (timeout, then 429 twice) | 1 of 3 | `gap_tentative`, abstract | 0 (`empty`) |
| 11 | `.local/live-df11-2026-12-11` | 212 s (discovery 57, fast path 155) | 3, **0**, 0, 8 | success, 12 records | 3 of 3 | `insufficient_evidence` (`reasoner:context_limit`) | **2** |
| 12 | `.local/live-df12-2026-12-12`, session `ca705cbac3b54694b6a502d4a2b2daaa`, job `1e5d614a4bdd490d8496b66a2e51c602` | **251 s** (discovery 52, fast path 199) | 3, 1, 3, 9 (16 of 18) | success, 12 records | 3 of 3 | **`not_novel`, verified** | **1** |

- **Run 10.** The study the decision cited had no full text, so both checks were skipped (`no_indexed_full_text`). The one limitation read (the single full-text study) came back `evidence_found_unverified`, so there was no signal. Led to the RD-12 backoff.
- **Run 11.** Gaps: 3 limitation reads (2 verified, 1 `inference_unavailable`), 4 signals, 2 supported `author_reported` gaps (simulation-only evaluation, hardware measurements still needed; multiple early exits as future work). The decision was refused before dispatch: the brief (12 studies, 48 abstract items) measured 29,638 with 400-character quotes, and `.env` sets a 4,000-token output reserve, over 32,768 (a check at default settings had fit, at 32,138). With the 250 cut it measures 31,111 and fits (offline, same snapshot).
- **Run 12 verdict.** Counterexample *Sustainable Edge Intelligence Through Energy-Aware Early Exiting* (arXiv 2305.14094; matched purpose, mechanism, evaluation). The full-text check (`fully_supported`, p. 1 and p. 5) confirms a finite battery in the model, a controller that chooses early exit or full computation at each slot, and a threshold-structured optimal policy. The brief fit at the 400 cut (42 items, 30,233), so the ladder was not exercised live.
- **Run 12 gap** (`moderate`, `author_reported`, verified): the finite-battery early-exit policy is analysed with one early and one final exit, and the authors name multiple early exits as future work. Question: in a finite-battery IoT setting, how does a multi-exit policy whose thresholds adapt to remaining battery energy compare with a fixed-threshold policy in accuracy and correctly processed events?
- **Observations.**
  - The multiple-early-exits gap appeared in runs 8, 11 and 12 from the same verified future-work statement.
  - The verdict varies across runs on the same idea (`gap_tentative` in runs 7–10, `not_novel` in run 12), with the screened abstracts and the model's reading of "remaining battery energy" versus "energy availability".
  - A check is `verified` when its own claim is fully supported. In run 12 the claim ("the optimal EE policy has a threshold structure") is narrower than the check's question (does it adapt to remaining stored battery energy). The quotes do support a battery-dependent policy, but the check does not require the claim to answer the question.
- **Offline suite.** 449 tests pass, 4 skipped.

### 2026-12-12 · Spec alignment audit (documents only)

Every spec was checked against the code on `feature/engine-3` and updated where it had drifted. No code changed.

- **Budget and status.** `ARCHITECTURE.md`, `ROADMAP.md`, `README.md`, `specs/README.md`, `platform/README.md` and this folder's README said 15 calls and five minutes, and listed DF-01 to DF-08. They now say 18 calls, 8 reserved for gaps, about six minutes, and DF-01 to DF-09. They also give the status per engine.
- **This folder.** `spec.md` gained the run commands and the measured acceptance status, and DF-08/DF-09 are back in order. `plan.md` now describes the code as built: stage flow, file table including `signals.py` and `literature.py`, budget constants with their files, storage keys and tests. `tasks.md` gained DF-T6 and DF-T7 (done) and DF-T8 to DF-T10 (open).
- **Engine 4.** The plan, tasks and spec status now describe the build. They had listed `repository.py`, `engine.py`, `tests/gaps/` and new tables, none of which exist. The spec now defines `evidence_ids` as Engine 3 evidence IDs.
- **Engine 5.** A decision-first amendment (EV-A to EV-F; approved by the owner later the same day, together with the platform amendments and DF-T8) and the facts its implementer needs: where the candidates are stored, the ID space, the 25-study admission cap and the one-document-per-study constraint. The plan lists the existing functions to reuse.
- **Platform.** Orchestration, backend API and frontend each have a short proposed amendment for the fast path.
- **Other specs.** Stale status lines in the RAG and document-processing plans and the Engine 2 spec are fixed. The RC-T07 real-data audit note now points at the live databases. "Semantic Scholar" is replaced by CORE in specs 005, backend API, frontend and evaluation.
- **Commands.**

```powershell
python $env:TEMP\linkcheck.py   # relative links and anchors in every changed Markdown file
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest discover -s tests
```

- **Result.** Link check: 25 files, one missing target, `frontend/src/`. That link predates this audit and points to the dashboard folder, which does not exist yet. The test result is recorded below.
- **Offline suite.** 449 tests pass, 4 skipped (94 s).

### 2026-12-12 · DF-T8: a check must confirm its question (owner approved)

- **Change.** `gaps/decide.py` adds `judge_answers`. After the checks, one batched Luna call rates each fully supported claim against its question: `confirms`, `partly`, `contradicts` or `does_not_answer`. `confirmed()` now also requires `confirms`, so a narrower or contradicting claim stays a verified Engine 3 claim but no longer verifies the counterexample or a candidate's basis.
  - The judgement shares the 6-call check cap and keeps 1 call for itself, so a check runs only when 3 calls are left. Without a judgement, nothing is confirmed.
  - The judgement replays like the other calls. Results are stored under `result-v2:`, so an older job replays its decision and checks, and only the judgement is a new call.
  - `VerificationCheck` gains `answer` and `answer_reason`; `AnswerReply` is new. The shared `contracts.py` is unchanged.
- **Tests.**
  - `test_a_claim_that_does_not_confirm_its_question_leaves_the_verdict_abstract` covers `partly`, `contradicts` and a failed judgement.
  - Existing verdict tests now require `confirms`, and the "narrower" case of `test_gap_is_established_only_by_two_studies_with_their_own_verified_basis` checks that it does not establish a gap.
  - `test_checks_never_spend_the_calls_kept_for_gaps`: a budget of 4 gives 2 check calls and 1 judgement; a budget of 3 skips the check.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path + ";" + (Resolve-Path tests).Path
.venv\Scripts\python -m unittest tests.test_decision_first_engine4 tests.test_gap_discovery   # 29 tests OK
.venv\Scripts\python -m unittest discover -s tests                                           # 450 tests OK, 4 skipped
```

- **Live check (replay of run 12 on a copy, `.local/live-df12-dft8-2026-12-12`).** 14 s, **1 new Luna call** (the judgement); everything else replayed.
  - The counterexample's check (`fully_supported`, claim "The optimal EE policy has a threshold structure") was judged **`partly`**: "the threshold structure depends on confidence gain, not remaining stored battery energy".
  - The verdict is now `not_novel` at **abstract** tier, not verified. The literature gap (multiple early exits, `moderate`) is unchanged.

### 2026-12-12 · DF-T9: stability and timing (5 ideas × 2 runs, owner approved)

Live-provider demonstrations, not controlled experiments. The code was at `44b3378` (DF-T8 included). Each run used a new database `.local/live-dft9-<idea><round>-2026-12-12`, ideas from 2020 in English, with round a of all five ideas before round b. The commands were those of runs 4–12; the batch script and summary script are kept outside the repository.

| Idea | Run | Total (discovery) | Fast-path calls (screen, decision, checks, gaps) | Verdict | Decisive evidence | Gaps |
| --- | --- | --- | --- | --- | --- | --- |
| 1 Battery-aware early-exit thresholds | 1a | 262 s (35) | 17 (3, 1, 4, 9) | `gap_tentative`, abstract | 2 checks `evidence_found_unverified`, 1 study without full text | 2 |
| | 1b | 224 s (56) | 12 (3, 1, 0, 8) | `not_novel`, abstract | Counterexample rank 9, arXiv PDF available but not among the 6 tries | 1 |
| 2 RAG over scientific papers | 2a | 191 s (31) | 11 (3, 1, 1, 6) | `not_novel`, abstract (PaperQA) | Check `uncited_claim_terms` (claim began "Yes. …") | 1 |
| | 2b | 209 s (40) | 11 (3, 1, 1, 6) | `not_novel`, abstract (PaperQA) | Same | 1 |
| 3 LLM unit tests, mutation score | 3a | 300 s (49) | 16 (3, 1, 4, 8) | `not_novel`, abstract | Check `fully_supported`, judged **`partly`** (no mutation score) | 1 |
| | 3b | 308 s (43) | 15 (6, 1, 0, 8) | `gap_tentative`, abstract | Cited study rank 12, arXiv PDF available but not tried | 2 |
| 4 GNN money laundering, Bitcoin | 4a | 215 s (34) | 12 (3, 1, 0, 8) | `not_novel`, abstract | Counterexample rank 14, no open PDF | 3 |
| | 4b | 214 s (49) | 11 (3, 1, 0, 7) | `not_novel`, abstract | Counterexample rank 2, no open PDF | 3 |
| 5 Federated DP chest X-ray | 5a | 217 s (51) | 11 (3, 1, 0, 7) | `not_novel`, abstract (Fedhealth-Privacy) | Tried, publisher refused the PDF | 1 |
| | 5b | 232 s (56) | 12 (4, 1, 0, 7) | `not_novel`, abstract (Fedhealth-Privacy) | Same | 3 |

- **Acceptance.** 10 of 10 runs completed with no stage failure. Total time from submission: min 191 s, median 224 s, max (and 95th percentile of 10) **308 s**, under the 6-minute target. The highest fast-path count was **17** calls, within 18. Full text was obtained for 3 of 3 studies in every run.
- **Verdict stability.** Ideas 2, 4 and 5 gave the same verdict in both runs, and ideas 2 and 5 also the same counterexample. Ideas 1 and 3 flipped between `not_novel` and `gap_tentative`. Both are borderline: each hinges on a detail that abstracts rarely state (remaining battery energy; mutation score). Discovery returned different studies in each round, so the reasoner judged different abstracts.
- **Literature gaps.** All 10 runs returned 1–3 supported gaps. The same gap recurred in both runs for ideas 1 (multiple early exits), 2 (PaperQA assumes retrieved papers are correct), 4 (edge direction in the transaction graph) and 5 (communication efficiency). They are more stable than the verdict.
- **No verdict reached the verified tier.**
  - In 6 of 10 runs the decisive study had no indexed full text. It ranked beyond the 3 full texts obtained in 2 runs (1b, 3b, both with an open arXiv PDF), had no open PDF in 2 runs (4a, 4b), and was refused by the publisher in 2 runs (5a, 5b).
  - In 3 runs the check ran but did not confirm. In 2a and 2b Engine 2's verifier rejected a claim beginning "Yes." with terms not in the quote. In 3a DF-T8 correctly judged the claim `partly`.
  - In 1a, two candidate checks stayed `evidence_found_unverified`.
- **RD-12.** The arXiv lookup ran once per run and attached an arXiv version for every looked-up ID in all 10 runs. DF-T10 is not needed.
- **Screening retries.** 3b used 6 screening calls and 5b used 4 (invalid replies retried within the bound).

## Dashboard coverage profile
52 targeted tests passed across test_dashboard, test_dashboard_map, test_decision_first_engine2, test_decision_first_engine4 and test_acquisition. The local Chromium fixture passed. A single offline acquisition comparison with six distinct hosts returning simulated 403 responses after 500 ms each took 3.39 s sequentially and 1.31 s with three transfers. This measures failed-transfer latency only. Live end-to-end elapsed time, usable evidence yield and gap accuracy remain unmeasured for the new profile.

## Coverage v2
83 tests passed across decision-first Engines 2 and 4, dashboard and graph, verification ingestion and workflow, and demo reliability. The usage regression accepts a valid 1687-token fixture, rejects 2049 and checks replay. Browser checks used the existing plant report and simulated pending status. The previous live run took 802.4 seconds, analyzed 6 of 45 and lost six screening batches to oversized replies. New live timing and accuracy remain unmeasured.

## Five-engine audit, 2026-12-13

- Controlled checks. Python unittest discovery ran 707 tests with zero failures and four optional model tests skipped. The four passed separately with pinned local BGE and MiniLM enabled. Focused tests also passed for incomplete claims, support checks that include the proposed question, and scoped verification matches. The production frontend build passed.
- Live demonstration. Submitted the same offline leaf disease question through the dashboard with GPT-6.1 Sol. Discovery grouped 70 records into 69 studies and selected 25. Screening covered 15, with seven full texts acquired. Checked 65 initial graph links for study and citation identity. The reasoner ran and requested two full-text checks. The initial idea remained tentative.
- Verification ran five counter searches in two rounds, made 15 provider calls and analyzed 30 of 45 attempted studies overall. One refined limitation had verified support, one result remained provisional and one was uncertain. Verified support applies to the cited limitation only. The separate broad idea was not established as novel.
- Wall time was 770.3 s during concurrent testing. The previous 581.6 s run skipped the idea assessment after a context overflow and dispatched zero verification searches. These are different amounts of work. No accuracy percentage or overall speedup follows from this example.
- The cutoff rejection and stricter question support instructions were added after the live run reached synthesis. Those changes have controlled test coverage only. Historical records were left unchanged.

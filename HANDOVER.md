# Handover: Research Gap Discovery Assistant

**Date:** 2026-12-12 · **Branch:** `feature/engine-5`. It is based on `feature/engine-3` (`70d4692`, pushed); the Engine 5 commits after it are local until pushed. **Offline suite:** `Ran 676 tests — OK (skipped=4)`.

This is the entry point for the next developer. It summarises where the project stands and links to the detailed documents. For day-to-day working rules, read [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) (setup details, code map, spec-driven loop with AI agents) and [AGENTS.md](AGENTS.md) (repository rules).

---

## 1. Project overview

A researcher enters an idea. The assistant answers **"is this already done in the literature, or is there a gap?"** It then proposes up to five literature gaps, each backed by exact quotes from real papers. Engine 5 can then challenge those gaps with a counter-search.

A retained gap is a conclusion about the examined corpus on the recorded search date. It is not a claim of worldwide novelty.

**Architecture.** The system is a local, single-user modular monolith.
- **Storage.** SQLite holds the authoritative state: jobs, sessions, studies, documents, passages, evidence, call ledger and decisions. ChromaDB plus SQLite FTS5 index the passages.
- **Embeddings.** They run locally (pinned Sentence Transformers models).
- **Models.** All model calls go through a local OmniRoute gateway to the included `chatgpt/gpt-6-luna` route. Paid and fallback routes are disabled.
- **Documents.** [ARCHITECTURE.md](ARCHITECTURE.md) is the approved baseline, with the implementation status in its first section. [ROADMAP.md](ROADMAP.md) gives the build order, with implementation and validation tracked separately. [image.png](image.png) is the engine diagram.

```text
submit idea ─► Engine 1 discovery ─► decision-first fast path (Engines 2–4) ─► Engine 5 verification (opt-in)
               worker --discover       python -m research_gap.gaps               python -m research_gap.verification
               ~25 ranked studies      verdict + up to 5 literature gaps        retain / refine / reject / uncertain
               1 Luna call             at most 18 Luna calls, ~6 min            at most 16 Luna calls, ~8 min
```

## 2. Implementation status of the five engines

| Engine | Implementation | Validation and acceptance | Spec |
| --- | --- | --- | --- |
| Foundation and job lifecycle (Milestones 1–2) | Done | Verified offline: data checks, API, restart and resume | [000-research-foundation](specs/000-research-foundation/spec.md), [000-local-job-lifecycle](specs/000-local-job-lifecycle/spec.md) |
| 1 · Discovery | Done (OpenAlex, CORE, arXiv; RD-12) | Verified offline; used in every live run (DF-T9, EV-T11, EV-T12) | [001](specs/001-research-discovery/spec.md) |
| Acquisition and RAG (Milestone 4) | Done | Verified offline; used live (DF-T9) | [document processing](specs/002-research-understanding/document-processing/spec.md), [RAG](specs/002-research-understanding/rag/spec.md) |
| 2 · Understanding | Done | **Production acceptance on fresh papers is open** (§9) | [002](specs/002-research-understanding/spec.md) |
| 3 · Comparison | Done | **Real-data audit RC-T07 layer 4 is open** (§9) | [003](specs/003-research-comparison/spec.md) |
| 4 · Gap discovery | Done on the decision-first fast path (DF-T0 to DF-T9) | Live-demonstrated (10 runs, DF-T9); DF-T11 only proposed | [004](specs/004-gap-discovery/spec.md), [decision-first](specs/platform/decision-first/spec.md) |
| 5 · Evidence verification | Done (EV-T00 to EV-T13) | Offline acceptance passes. EV-T11 and EV-T12 were validated live. **EV-T13 live validation (Parts A and B) is pending** (§7) | [005](specs/005-evidence-verification/spec.md) |
| Workflow orchestration, backend API, dashboard (Milestone 8), controlled experiment (Milestone 9) | Not started; the specs are ready | — | [platform](specs/platform/README.md) |

## 3. Install and configure

Windows and PowerShell, Python 3.11 or later, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,discovery,acquisition,rag]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
New-Item -ItemType Directory -Force .local | Out-Null
```

- **Interpreter.** Always use `.venv\Scripts\python`. A system or Anaconda Python usually lacks PyMuPDF.
- **Embedding models.** Download the two pinned models once; the [Engine 2 handoff](specs/002-research-understanding/developer-guide.md#set-up-locally) has the commands. They load from the local cache at run time.
- **`.env`.** Use [.env.example](.env.example) as the template. Fill in `OPENALEX_API_KEY`, `CORE_API_KEY`, `OMNIROUTE_API_KEY`, `RG_ENGINE2_SETTINGS` (its `billing_mode` must be `included_plan`) and, where needed, `RG_OMNIROUTE_BASE_URL` and `RG_OMNIROUTE_MODELS`.
  - `.env` and `.local/` are git-ignored. Never commit them, and never paste key values into a chat, a log or a commit.
- **OmniRoute.** Install OmniRoute (npm) and start it. Connect the ChatGPT plan in its dashboard, then check that `http://127.0.0.1:20128/v1/models` lists `chatgpt/gpt-6-luna`.
  - The gateway receives the idea, titles, abstracts and selected passages, so test with **public topics only**.
- **Offline tests need none of this.** They use fakes and frozen fixtures.

## 4. Run the engines and the pipeline

There is no unified worker yet (§10). The stages are separate commands on one SQLite database per run.

- **Live runs:** each spends plan quota. Use a new folder under `.local/` for every run.
- **Replay:** every stage replays with **zero** model calls when re-run.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONIOENCODING = "utf-8"
$D = ".local/live-mytopic-2026-12-13"
New-Item -ItemType Directory -Force "$D/logs" | Out-Null

# 0. Submit an idea (or POST /research/jobs through the API below). Prints the session and job IDs.
.\.venv\Scripts\python -c "from pathlib import Path; from datetime import date; from research_gap.jobs.contracts import SubmitResearch; from research_gap.jobs.repository import JobRepository; r = JobRepository(Path('$D/jobs.sqlite3')); r.initialize(); print(r.submit(SubmitResearch(idea='Retrieval-augmented generation for answering questions over scientific papers', date_from=date(2020, 1, 1), language='en')).model_dump_json())"

# 1. Engine 1 discovery
.\.venv\Scripts\python -m research_gap.jobs.worker --database "$D/jobs.sqlite3" --discover --once

# 2. Engines 2–4: the decision-first fast path (verdict and literature gaps)
.\.venv\Scripts\python -m research_gap.gaps --database "$D/jobs.sqlite3" --session-id <S> --job-id <J> `
  --storage "$D/sources" --vector-path "$D/vectors" > "$D/logs/fastpath.json" 2> "$D/logs/fastpath.log"

# 3. Engine 5 evidence verification (opt-in, after the fast path)
.\.venv\Scripts\python -m research_gap.verification --database "$D/jobs.sqlite3" --session-id <S> --job-id <J> `
  --storage "$D/sources" --vector-path "$D/vectors" > "$D/logs/verify.json" 2> "$D/logs/verify.log"
```

Other entry points:

| Command | What it does |
| --- | --- |
| `python -m research_gap.jobs.api --database DB --port 8001` | FastAPI job lifecycle (submit, poll); see the [Engine 1 API guide](specs/001-research-discovery/api-guide.md) |
| `python -m research_gap.jobs.worker --database DB --fixture FILE` | Offline fixture worker (Milestone 2) |
| `python -m research_gap.acquisition ...` | Acquisition and indexing of a completed discovery job, on its own |
| `python -m research_gap.understanding ...` | Engine 2 strategies (comprehensive reading, evaluation) |
| `python -m research_gap.comparison {list-corpora,build,show} ...` | Engine 3: inspect or build a snapshot |
| `python -m research_gap.gaps ... --through compare` | The fast path, stopped after the Engine 3 snapshot |
| `python -m research_gap.verification ... --rounds 1` | Engine 5 with one critic round instead of two |
| `python -m research_gap.verification.audit historical OUT.json RUN_DIR...` | Read-only Engine 5 audit of saved runs: zero-call replay and re-finalization, run on temporary copies |

Only one analysis runs at a time; a second fails with `WorkerBusy`.

## 5. Offline test suite

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests -v
```

- **Last result:** `Ran 676 tests in 389.362s — OK (skipped=4)`. That is 676 collected, 672 passed, 4 skipped, 0 failed and 0 errors.
- **The 4 skips** need the pinned MiniLM and BGE model caches.
- **Engine 5 tests** live in `tests/verification/`. Run one file with `$env:PYTHONPATH = "src;tests"` and `-m unittest discover -s tests/verification -t tests -p "test_gap_validity.py" -v`.
- **Framework.** Use `unittest` only; do not add pytest-only dependencies.

## 6. Engine 5: implementation and validation results

**What it does.**
- **Input.** Engine 5 takes the fast path's literature gaps (`CandidateRevision`s).
- **Each round** (at most 2):
  1. A critic call plans supporting and counter queries.
  2. Up to 10 new studies are found and screened, plus targeted full-text checks.
  3. A reassessment call follows.
- **Outcomes.** Each gap ends `retain`, `refine` (a new revision), `reject` or `uncertain`, against a recorded corpus version.
- **Budget** (EV-C, fixed by the owner): at most 16 Luna calls, 8 per round, 45 attempted studies in total, 10 new studies per round, and about 600 s.
- **Code.** `src/research_gap/verification/`; `workflow.py` is the controller.

**Built in tasks EV-T00 to EV-T13** ([tasks.md](specs/005-evidence-verification/tasks.md)). Every task has a folder with `task.md` and `evaluation.md`.
- **EV-T12, adjudication (rule EV-O).** Every `reject` and `retain` is checked against its quotes in a blind adjudication call within the same budget. Anything not upheld fails closed to `uncertain` and is never flipped.
  - A retain is `verified` or `provisional` depending on its evidence tier.
  - A carried-forward retain keeps its codes (D-T12-1).
- **EV-T13, gap validity, consistency, replay versioning and study labels.**
  - **Gap form.** The adjudication call also classifies the gap form, so a reported finding or an unclear claim cannot be retained. A missing evaluation needs an explicitly stated absence. A conflict needs direct quotes from 2 distinct studies.
  - **Consistency.** An incompatible verdict on identical evidence fails closed (`adjudication_inconsistent`).
  - **Rule pinning.** Each run pins its rule set (`ev-t12` or `ev-t13`), so older runs replay under their original semantics with zero calls.
  - **Study labels.** Brief-local study labels ("S12") cannot enter new claims, and each call's label map is stored.
  - **D-T13-1.** This defect (a resumed round re-sent its stored critic calls) is fixed.
  - **Details:** [EV-T13 task](specs/005-evidence-verification/tasks/EV-T13-gap-validity/task.md).

**Validation results** ([verification.md](specs/005-evidence-verification/verification.md)). These are live demonstrations on public topics, not experimental results.

| Set | Runs | Calls and time | Outcome |
| --- | --- | --- | --- |
| EV-T11 (before adjudication) | 1 probe + 6 stability runs | At most 6 calls a round and 12 a run; 115–356 s | 14 decisions: 11 retain, 1 reject, 2 uncertain. The probe's reject was later shown to be unsupported. 7 of 7 zero-call replays were identical |
| EV-T12 set 1 (adjudication v1) | 6 | 9–15 calls a run, at most 8 a round; 190–387 s | All 4 unsupported live rejects were stopped. The controlled v2 re-adjudication agreed with the manual audit on 17 of 18, with identical verdicts over 2 passes |
| EV-T12 set 2 (adjudication v2) | 6 | 7–14 calls a run, at most 7 a round; 150–440 s | 10 retain (8 verified, 2 provisional), 0 reject, 2 uncertain. The audit agreed on 12 of 15 (3 upholds of restated findings, fixed by EV-T13). 6 of 6 zero-call replays were identical |
| EV-T13 (offline) | 19 saved runs replayed | 0 calls, 0 new rows, originals unchanged | 29 new tests pass. The rules reproduce the expected decisions on the 33 items of the frozen dataset `engine5-adjudication-v2` |

**Reproducible artefacts (tracked).**
- **Frozen datasets.** `evaluation/datasets/engine5-critic-v1.json`, `engine5-adjudication-v1.json` and `engine5-adjudication-v2.json`. Their provenance, freeze hashes and usage limits are in the [datasets README](evaluation/datasets/README.md).
- **Sanitised historical checks.** `evaluation/results/engine5-ev-t13-historical-checks.json` holds hashes, counts, gap IDs and codes, with no paper text.
- **Saved live runs.** They are in `.local/`, which is git-ignored and not in the repository. The tracked audit command reproduces the checks wherever those folders exist.

## 7. Pending: EV-T13 live validation (Parts A and B)

EV-T13 is verified offline only. Whether the model assigns gap forms reliably is **unknown** until this validation runs. It needs **owner approval** before any live call.

**Part A: controlled re-adjudication of the frozen dataset.**
- **What runs.** The 33 historical items of `engine5-adjudication-v2` are re-adjudicated under `ev-t13`, in 2 passes, batched as in the original calls.
- **Size.** About 22 calls a pass (44 in total), about 25–45 minutes.
- **Prerequisite.** A small tracked command `audit readjudicate`, with its own ledger, has to be built and tested offline first. It does not exist yet.

| Threshold | Requirement |
| --- | --- |
| A1 | All 4 reported-finding false accepts are not upheld, in both passes |
| A2 | At least 8 of 9 legitimate retains are upheld in each pass. Any failure ends `uncertain`, never `reject`, and no tier is promoted |
| A3 | All 5 unsupported rejects fail, in both passes |
| A4 | No absence claim is upheld without a stated absence that the reviewer confirms in the quote |
| A5 | Gap form matches the manual labels on at least 29 of 33 per pass. Decisions agree between the passes on at least 31 of 33 |
| A6 | At most 23 calls a pass, and no schema failure after the allowed retry |

If any of A1–A4 fails, stop and report. Do not run Part B.

**Part B: 6 fresh full runs.**
- **What runs.** Ideas 2, 4 and 5, runs a and b, under `ev-t13` with unchanged budgets. The ideas are listed in the DF-T9 entry of the [decision-first verification](specs/platform/decision-first/verification.md).
- **Size.** 7–16 calls a run, about 42–96 in total, about 15–45 minutes. Each run is then replayed with zero calls.

| Threshold | Requirement |
| --- | --- |
| B1 | Every run is pinned to `ev-t13` and stays within 16 calls, 8 a round, 45 studies and the time bound. EV-C is unchanged |
| B2 | No final retain that the manual audit judges a reported finding |
| B3 | No study label in a new claim or question, and every label in critic text resolves through its map |
| B4 | All 6 zero-call replays give identical JSON |
| B5 | Every `adjudication_inconsistent` case is reported and audited |

**Reporting.** Record the results in the EV-T13 `evaluation.md` and in `verification.md`, as live demonstrations kept separate from controlled experiments.

## 8. Known limitations and technical debt

**Engine 5** (full list in [verification.md](specs/005-evidence-verification/verification.md#remaining-limitations-milestone-7) and the [EV-T12 task](specs/005-evidence-verification/tasks/EV-T12-adjudication/task.md)):
- **Gap-form accuracy is unknown live.** On the frozen dataset, the rules were checked against the AI-assigned labels; that is not model accuracy. The dataset is a development and regression set, not a held-out set, and the owner has not reviewed its labels.
- **P-1 (open).** Full-text checks ask the open question and accept only positive claims. Live, the round checks verified nothing (23 checks, 0 verified). The verified tiers come from the fast path's limitation reads.
- **P-3 (open).** The adjudicator still reads the critic's note in the same call; isolation is partial. A note-free second call would need a budget decision.
- **O-T12-2.** A correct "this is a finding, not a gap" reject cannot pass. The reject rules were kept unchanged on purpose.
- **Consistency coverage.** The rule works within one run and only on identical evidence. Paraphrased evidence is not compared.
- **Retains are search-bounded,** not proof of absence. Large round-2 briefs omit earlier studies (`brief_truncated`).
- **Older runs' labels.** Runs recorded before EV-T13 have no label maps, so their study labels stay explicitly unresolved.

**Project-wide:**
- **`source_documents` keeps one document per study.** An abstract-only study cannot be upgraded to full text in the same job. This blocks DF-T11 (verifying the decisive study's full text) and Engine 5 re-reading old studies. It needs an owner-approved SQLite migration, tested on a fresh database and on a copy of a live one.
- **Fast-path verdicts are mostly abstract tier.** All 10 DF-T9 verdicts were abstract tier.
- **Live results vary between runs.** Discovery and screening differ, so live results are never experimental evidence.
- **Small live samples, one route.** All live samples are small and use one model route. arXiv rate limits can make coverage partial; it is reported, never hidden.
- **Legacy scaffold.** The empty `backend/` folder is legacy; do not use it.

## 9. Pending acceptance outside Engine 5

- **Engine 2 production acceptance.**
  - **Status.** The earlier small audit found 2 false accepts in 7 outputs. A targeted recheck blocked both, but acceptance on **fresh papers** is still open.
  - **To do.** Run the acceptance procedure in [002 verification](specs/002-research-understanding/verification.md) on new live jobs and record the per-claim audit.
- **Engine 3 real-data audit (RC-T07 layer 4).**
  - **To do.** Run the Engine 3 evaluation read-only on a **copy** of a finished live job database, with no model calls. Record the results in [003 verification](specs/003-research-comparison/verification.md).
  - **Data.** Make a fresh live run first; `.local/` runs are not in the repository.

## 10. How to continue

Work one task ID at a time through the spec → tests → code → `verification.md` loop ([DEVELOPER_GUIDE.md §5](DEVELOPER_GUIDE.md#5-how-to-work-spec-driven-development-with-an-ai-coding-agent)). Get owner approval for architecture, evidence-policy, budget or provider changes, for shared-file changes, and for any live run. In dependency order:

1. **Close Engine 5.** Run the EV-T13 Part A and Part B validation (§7) once approved, then the merge review of `feature/engine-5` into `team/integration`.
2. **Unified worker** ([workflow orchestration](specs/platform/workflow-orchestration/spec.md), WO-T01 to WO-T05).
   - **Goal.** One worker mode (for example `--full`) that runs discovery, the fast path, then Engine 5.
   - **Budget.** One budget ledger aggregates the stages without reserving twice.
   - **Compatibility.** `--fixture` and `--discover` must keep working.
3. **API read layer** ([backend API](specs/platform/backend-api/spec.md), BA-T01 to BA-T05).
   - **Report.** A session-scoped `DashboardReport` carries the `DecisionResult` and the `VerificationResult`.
   - **Citations.** Citation trace endpoints.
   - **Configuration.** A config view that leaks no keys.
   - **Study labels.** Resolve critic and adjudicator labels through `research_gap.verification.labels`, never by guessing: `call_map` takes the stored per-call map, and `resolve_engine4` handles Engine 4 signal labels. A legacy run without a map shows the label as unresolved.
4. **Dashboard, Milestone 8** ([frontend](specs/platform/frontend/spec.md), FE-T01 to FE-T07).
   - **Stack.** React and TypeScript in `frontend/`.
   - **What it shows.** The verdict first, then the gaps, then each gap's revision history and Engine 5 decision, with the supporting and challenging passages, coverage and usage.
   - **Status.** Not started; it needs the owner's go-ahead.
5. **Controlled experiment, Milestone 9** ([evaluation](specs/platform/evaluation/spec.md)).
   - **Scope.** Four systems (basic LLM, standard RAG, fixed workflow, adaptive workflow) under matched model, tools, starting corpus, frozen pool and budgets.
   - **Separation.** Keep it strictly separate from live demonstrations.

## 11. Document map

| Document | Use it for |
| --- | --- |
| [README.md](README.md) | Project summary and team workflow |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Approved behaviour, contracts, evidence policy and budgets |
| [ROADMAP.md](ROADMAP.md) | Milestones, dependencies, implementation and validation status |
| [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | Setup details, code map, storage keys, lessons, AI-agent workflow |
| [AGENTS.md](AGENTS.md) | Rules for coding agents and contributors |
| [specs/README.md](specs/README.md) | Spec index by engine |
| [specs/platform/README.md](specs/platform/README.md) | Decision-first path, orchestration, API, frontend, evaluation |
| [Engine 5 spec](specs/005-evidence-verification/spec.md) · [plan](specs/005-evidence-verification/plan.md) · [tasks](specs/005-evidence-verification/tasks.md) · [verification](specs/005-evidence-verification/verification.md) | Engine 5 requirements, design, task list and results |
| [Decision-first spec](specs/platform/decision-first/spec.md) · [plan](specs/platform/decision-first/plan.md) · [tasks](specs/platform/decision-first/tasks.md) · [verification](specs/platform/decision-first/verification.md) | Engines 2–4 fast path |
| [Engine 2 developer guide](specs/002-research-understanding/developer-guide.md) | Engine 2 setup, models and Engine 3 integration |
| [Engine 1 API guide](specs/001-research-discovery/api-guide.md) | Job API and polling |
| [evaluation/datasets/README.md](evaluation/datasets/README.md) | Frozen datasets, freeze hashes and provenance |

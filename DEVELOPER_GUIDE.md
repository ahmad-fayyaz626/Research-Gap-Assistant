# Developer guide and handover

**Updated:** 2026-12-12 · **Branch:** `feature/engine-5` (Engine 5 on top of `feature/engine-3`) · **Offline tests:** `Ran 676 tests — OK (skipped=4)`

> **Start with [HANDOVER.md](HANDOVER.md).** It has the current status of all five engines, the Engine 5 results, the pending validation and the next steps. This guide keeps the working details: setup, code map, storage keys, rules and the spec-driven loop. Some sections below describe the state before Engine 5 was built; where they differ, HANDOVER.md and the Engine 5 specs are current.

This guide is for the next developer. It covers what the system does today, how to run it, where each piece lives and what to build next. It also covers how to build each next task with an AI coding agent, spec first. Read it once from top to bottom, then use the [spec index](specs/README.md) as your map.

---

## 1. What the system does today

A researcher gives an idea. The system answers one question: **is this idea already done in the literature, or is there a gap?** Then it proposes up to five literature gaps, each backed by quotes from real papers.

It runs as two commands on one SQLite database:

```text
python -m research_gap.jobs.worker --discover   Engine 1  find and rank 25 studies         1 Luna call, about 50 s
python -m research_gap.gaps                     the decision-first fast path:
   1 screen    Engine 2  read the top 12 abstracts, cite sentences   3 calls, 5 in flight
   2 acquire   Milestone 4  download up to 3 open PDFs (6 tries)      0 calls
   3 index     RAG  local BGE embeddings, ChromaDB + SQLite FTS5      0 calls
   4 compare   Engine 3  matrix + evidence graph, pinned snapshot     0 calls
   5 decide    Engine 4  verdict + targeted full-text checks          1 call; checks + judgement <= 6
   6 gaps      Engine 4  up to 5 grounded literature gaps             8 or more calls (reserved)
```

**Final verdicts** (`gaps/contracts.py`, `FinalVerdict`):

| Verdict | Meaning |
| --- | --- |
| `not_novel` | One counterexample study matches the idea's purpose, mechanism and evaluation, with quotes. |
| `gap_tentative` | Candidates exist, but the evidence is from abstracts or the checks did not confirm them. |
| `gap_established` | Candidates were confirmed by a full-text check that answers the question. |
| `insufficient_evidence` | The corpus cannot decide. |

Every verdict carries an **evidence tier**: `abstract` or `verified`. It is `verified` only when a targeted full-text check returns a fully supported claim that a judgement call rated `confirms` (DF-T8).

**Measured (DF-T9, 10 live runs, 2026-12-12):** every run finished, in 191–308 s from submission (95th percentile 308 s; the target is 6 minutes). No run used more than 17 Luna calls, and every run returned gaps. 3 of 5 ideas gave the same verdict twice. **All 10 verdicts were abstract tier.** The decisive paper was missing as full text in 6 runs. In 2 of those, an open PDF existed (see DF-T11 in section 7).

Full requirements: [decision-first spec](specs/platform/decision-first/spec.md) (`DF-01`–`DF-09`). How it is built: [plan](specs/platform/decision-first/plan.md). Every live run: [verification](specs/platform/decision-first/verification.md).

### Status by engine

| Engine / module | Status | Spec |
| --- | --- | --- |
| Foundation, job lifecycle (Milestones 1–2) | Done | [000-research-foundation](specs/000-research-foundation/spec.md), [000-local-job-lifecycle](specs/000-local-job-lifecycle/spec.md) |
| Engine 1 Discovery | Done | [001](specs/001-research-discovery/spec.md) |
| Acquisition + RAG (Milestone 4) | Done | [document processing](specs/002-research-understanding/document-processing/spec.md), [RAG](specs/002-research-understanding/rag/spec.md) |
| Engine 2 Understanding | Done; production acceptance on fresh papers is still open | [002](specs/002-research-understanding/spec.md), [Engine 2 handoff](specs/002-research-understanding/developer-guide.md) |
| Engine 3 Comparison | Done; RC-T07 layer 4 (real-data audit) is still open | [003](specs/003-research-comparison/spec.md) |
| Engine 4 Gap discovery | Done on the fast path | [004](specs/004-gap-discovery/spec.md) |
| Decision-first fast path | DF-T0..DF-T9 done; DF-T11 proposed | [decision-first](specs/platform/decision-first/tasks.md) |
| Engine 5 Evidence verification | Built on branch `feature/engine-5` (EV-T00..EV-T13, 2026-12-12). EV-V01..EV-V05 pass offline. Live: EV-T11 (7 runs) and EV-T12 (12 runs); the budget is EV-C unchanged (B-T12: keep). EV-T12 adds evidence adjudication. EV-T13 adds gap-form and consistency rules, rule-set pinning and study-label maps; it is verified offline, and its live validation (Parts A and B) awaits owner approval. Limitations are in its verification.md | [005](specs/005-evidence-verification/spec.md), [tasks](specs/005-evidence-verification/tasks.md) |
| Workflow orchestration, backend API, frontend, evaluation | Not started; specs are ready | [platform](specs/platform/README.md) |

---

## 2. Set up

Windows and PowerShell, Python 3.11 or later, from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,discovery,acquisition,rag]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
New-Item -ItemType Directory -Force .local | Out-Null
```

Always use `.venv\Scripts\python`. A system or Anaconda Python usually lacks PyMuPDF.

**Model weights.** Download the two pinned embedding models once (the [Engine 2 handoff](specs/002-research-understanding/developer-guide.md#set-up-locally) has the commands). At run time they load from the local cache, so embeddings never leave the machine.

**`.env` keys.** Fill these in yourself and never commit `.env`. Do not paste values into an AI chat, a log or a commit.

| Key | Needed for |
| --- | --- |
| `OPENALEX_API_KEY`, `CORE_API_KEY` | Live discovery; CORE also serves some PDFs. arXiv needs no key. |
| `OMNIROUTE_API_KEY`, `RG_OMNIROUTE_BASE_URL`, `RG_OMNIROUTE_MODELS` | Every Luna call. The gateway is local OmniRoute at `http://127.0.0.1:20128/v1` with only the `chatgpt/gpt-6-luna` route. |
| `RG_ENGINE2_SETTINGS` | Engine 2 and 4 model settings. `billing_mode` must be `included_plan`, or the fast path refuses to run. |

**OmniRoute.** Install OmniRoute (npm), connect a ChatGPT plan in its dashboard, and check that `/v1/models` lists `chatgpt/gpt-6-luna`. Keep paid providers and fallback routes disabled. The gateway receives the idea, titles, abstracts and selected passages, so test with **public topics only**.

**Offline tests need none of this.** They use fakes and frozen fixtures.

---

## 3. Run it

### Offline tests (run before and after every change)

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.\.venv\Scripts\python -m unittest discover -s tests -v
```

The whole suite takes about 3 minutes. To run one file, use for example `-m unittest tests.test_decision_first_engine4 -v`. Set `$env:PYTHONIOENCODING = "utf-8"` when you redirect output to a file; the Windows code page breaks on quotes otherwise.

### A live run (spends plan quota; use a public topic)

Use a new folder per run under `.local/`. It is git-ignored, so live runs from earlier sessions are not in the repository.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$D = ".local/live-mytopic-2026-12-13"
New-Item -ItemType Directory -Force "$D/logs" | Out-Null

# 1. Submit an idea (or use POST /research/jobs, see the Engine 1 API guide)
.\.venv\Scripts\python -c "from pathlib import Path; from datetime import date; from research_gap.jobs.contracts import SubmitResearch; from research_gap.jobs.repository import JobRepository; r = JobRepository(Path('$D/jobs.sqlite3')); r.initialize(); print(r.submit(SubmitResearch(idea='Retrieval-augmented generation for answering questions over scientific papers', date_from=date(2020, 1, 1), language='en')).model_dump_json())"

# 2. Discovery (Engine 1)
.\.venv\Scripts\python -m research_gap.jobs.worker --database "$D/jobs.sqlite3" --discover --once

# 3. Fast path: verdict + literature gaps. JSON result on stdout; one progress line per stage on stderr.
.\.venv\Scripts\python -m research_gap.gaps --database "$D/jobs.sqlite3" --session-id <SESSION_ID> --job-id <JOB_ID> `
  --storage "$D/sources" --vector-path "$D/vectors" > "$D/logs/fastpath.json" 2> "$D/logs/fastpath.log"
```

- `JobRepository` takes a `Path`, not a string.
- **Replay:** run the same `research_gap.gaps` command again. It makes **zero** model calls and prints the full stored `DecisionResult`, including `gaps`. This is the simplest way to read a finished result.
- `--through compare` stops after the Engine 3 snapshot. Use `python -m research_gap.comparison show ...` to inspect a snapshot.
- Only one analysis runs at a time. A second one fails with `WorkerBusy`.
- The DF-T9 entry of the [decision-first verification](specs/platform/decision-first/verification.md) lists the 5 public test ideas used and every result, which makes them good ideas to try first.

The job API and its polling flow are in the [Engine 1 API guide](specs/001-research-discovery/api-guide.md) (`python -m research_gap.jobs.api --database ... --port 8001`).

---

## 4. Code map

All backend code is in `src/research_gap/`. Tests are in `tests/`, frozen datasets in `evaluation/datasets/` and specs in `specs/`. The dashboard will go in `frontend/`. Do not use the empty legacy `backend/` folder.

| Folder / file | Engine | What it holds |
| --- | --- | --- |
| `contracts.py` | shared | `CandidateRevision`, `Decision`, study, passage and corpus contracts. **Do not change** without a coordinated team change. |
| `jobs/` | Milestone 2 | Job repository (SQLite), FastAPI (`api.py`), worker (`worker.py`, `--fixture` / `--discover`). |
| `discovery/` | Engine 1 | Planner, providers (OpenAlex, CORE, arXiv), ranking, workflow (RD-12 arXiv lookup, 429 back-off). |
| `acquisition/` | Milestone 4 | PDF fetcher, parser, `AcquisitionService.run` (selective full text), `source_documents`. |
| `rag/` | Milestone 4 | Chunker, `PassageIndex` (ChromaDB + FTS5), hybrid retrieval. |
| `understanding/` | Engine 2 | `preliminary.py` (screening), `on_demand.py` (targeted checks), `strategy_store.py` (the call ledger), `strategy_model.py` (OmniRoute adapter with pacing). |
| `comparison/` | Engine 3 | Matrix, graph (NetworkX), conflicts, gap checks, invariants (INV-01..INV-11), `engine.py`. |
| `gaps/` | Engine 4 | `brief.py`, `reasoner.py`, `validator.py`, `decide.py`, `signals.py`, `literature.py`, `runner.py`, `__main__.py`. |
| `verification/` | Engine 5 | `workflow.py` (controller), `critic.py`, `search.py`, `reconciler.py`, `adjudicator.py` (EV-O rule sets), `labels.py` (label resolver), `audit.py` (read-only replay and re-finalize checks), `__main__.py`. Ledger keys: [005 plan §5](specs/005-evidence-verification/plan.md). |
| `*_evaluation.py` | evaluation | Offline harnesses for retrieval, reranking and comparison. |

### Rules you must not break

These come from [AGENTS.md](AGENTS.md) and [ARCHITECTURE.md](ARCHITECTURE.md). The tests enforce most of them.

1. **Evidence.** Never invent study IDs, quotes or findings, and never create a factual edge without a cited span. Keep `unreported`, `insufficient_evidence` and `unavailable` distinct. An unknown is never evidence of absence. Abstract-tier evidence (`abstract_stated`) never counts toward labels, support counts, conflicts or an established gap (INV-11).
2. **Identity.** A preprint and its publication are one study. Do not merge distinct studies. Corpus snapshots are immutable; new documents make a new `corpus_id`. A PDF must be the exact version it is attached to.
3. **Budget.** Change budgets only through the constants in the [plan's budget table](specs/platform/decision-first/plan.md#budget-constants) (`MAX_LUNA_CALLS = 18`, `GAP_RESERVE = 8`, checks ≤ 6, gaps ≤ 5). Update the spec, `ARCHITECTURE.md` and the tests that assert them at the same time.
4. **Replay safety.** Every model call is reserved in SQLite before dispatch (`StrategyStore`). Re-running must make zero calls and create no duplicates. `StrategyStore` allows only one configuration per (job, strategy). To change what a stage stores, **version the result key** (as `result-v2:` in `decide.py`), not the configuration.
5. **Scope.** Scope every read and write by `session_id` and `job_id`.
6. **Shared files need coordination:** `contracts.py`, `jobs/`, `pyproject.toml`, SQLite schema migrations and shared fixtures. Test a migration on a fresh database and on a copy of an existing one.
7. **Frozen datasets** change only under a new dataset ID (for example `engine3-scenarios-v2`); the `-v1` files stay untouched.
8. **Secrets.** Credentials stay in `.env` and never appear in files, logs or prompts.

### Where fast-path results are stored

There are no extra tables. Everything is in the Engine 2 strategy ledger (`engine2_strategy_plans`):

| Strategy | Document / key | Content |
| --- | --- | --- |
| `decision` | `@decision`, key `result-v2:` + idea + snapshot; `@decision:answers` | `DecisionResult` (without gaps); the answer judgement call |
| `gap_discovery` | `@gaps`, key `result:` + idea + snapshot | `GapDiscoveryResult`, **the input to Engine 5** |
| `fast_path` | `@fast_path`, `initial_snapshot:<corpus_id>` | The pinned first snapshot |
| `on_demand` | per check | Targeted checks and limitation reads |

`CandidateRevision.evidence_ids` holds **Engine 3 evidence IDs**, not passage IDs.

---

## 5. How to work: spec-driven development with an AI coding agent

This project is built spec first. Every module folder under `specs/` has four files:

| File | Answers | When you touch it |
| --- | --- | --- |
| `spec.md` | *What* must be true: requirement IDs (e.g. `EV-01`), inputs and outputs, failure cases, acceptance criteria | Before any code. Changes to evidence policy, architecture, providers or budgets need **owner approval**. |
| `plan.md` | *How* it will be built: files, contracts, storage, libraries | Before code; keep it "as built" afterwards. |
| `tasks.md` | *Order*: task IDs (`EV-T01`…), dependencies, pass conditions, status | Mark a task done only when its pass condition is shown. |
| `verification.md` | *Proof*: exact commands, results, dates and limitations | After every task and every live run. |

### The loop for one task

1. **Pick** the next task whose dependencies are done in its `tasks.md`.
2. **Read** `AGENTS.md`, the module `spec.md`, `plan.md` and `tasks.md`, plus the code the plan names.
3. **Close spec gaps first.** If the spec is vague, wrong or out of date, fix the spec (and plan) before coding. If the fix touches evidence policy, architecture, budgets or a shared file, stop and get the owner's approval.
4. **Write the tests first** from the pass condition and acceptance criteria. Use `unittest` only, with fakes for the model and providers. Cover a known counterexample, unavailable or partial evidence, invalid model output and replay after interruption.
5. **Implement** the smallest change that passes them, inside the files the plan names.
6. **Run the full offline suite.** Everything must pass.
7. **Run the acceptance check** through the real entry point. Live runs need approval, a public topic and a new `.local/` folder.
8. **Record** the commands, results and limitations in `verification.md`, set the task status in `tasks.md`, and update the plan if the build differed.
9. **Commit** one task per commit with a message that names the task ID. Push and open a PR into `team/integration` when the owner agrees.

### Working with an AI coding agent (Claude Code, Codex, Cursor…)

The agent reads `AGENTS.md` automatically in most tools. Make it work the loop above:

- **Give it one task ID and the spec paths**, not a vague goal. A good opening prompt:

  > Implement EV-T01 from `specs/005-evidence-verification/tasks.md`. First read `AGENTS.md`, `DEVELOPER_GUIDE.md`, and `spec.md`, `plan.md` and `tasks.md` in that folder, plus the code they name. Before writing code, list any spec gaps or contradictions with the code and wait for my answer. Then write `unittest` tests for the pass condition, implement, run the full offline suite, and update `verification.md` and `tasks.md`. Do not change `src/research_gap/contracts.py`, budgets or evidence rules without asking me. Do not run live calls.

- **Ask for a plan before code** on anything larger than a small fix (plan mode in Claude Code). Check the plan against `spec.md` yourself.
- **Make it prove claims.** It should name the file and line, run the test, and paste the real result. Do not accept "should work".
- **Keep sessions small.** Use one task per session. Start a fresh session for the next task; the specs carry the context, so the chat history does not need to.
- **Keep secrets out.** Never paste `.env` values into a prompt. The agent may report only whether a key is set.
- **Approve live calls and installs yourself.** A live run sends text to the gateway and spends quota. Installing a package changes `pyproject.toml`, a shared file.
- **Review the diff.** Look for silently widened budgets, removed `unreported`/`unavailable` handling, tests weakened to pass, new tables without a migration test, and IDs or quotes that were made up.

A review prompt that works well:

> Review the diff against `specs/<module>/spec.md` and `AGENTS.md`. For each requirement ID touched, say whether the code and tests satisfy it, with file:line. List any evidence-policy, budget, replay-safety or session-scope violations.

---

## 6. Lessons that cost time

- **Context fit.** `.env` `RG_ENGINE2_SETTINGS` sets `output_tokens` 4000. Check a request's fit with the *effective* settings, not the defaults. The decision brief shortens quotes (400 → 250 → 150) instead of dropping items.
- **arXiv returns 429 intermittently.** Discovery waits 10 s before retrying (`ARXIV_BACKOFF` in `discovery/workflow.py`), within the time budget. The RD-12 lookup succeeded in all 10 DF-T9 runs.
- **Exact-version PDFs.** Never attach an OpenAlex-listed arXiv PDF to a non-arXiv version of a study.
- **CORE PDFs** come through the CORE API. A redirect to an arXiv abstract page is followed to the https arXiv PDF.
- **Luna pacing.** Allow about 12.5 s per call. The adapter allows at most 6 dispatches in any 62 s window, with up to 5 in flight. A quota or payment error stops all dispatch.
- **Windows.** Use `PYTHONIOENCODING=utf-8`. In PowerShell 5.1 a commit message with quotes breaks; use `git commit -F <file>` or a Bash heredoc.
- **Live runs vary.** The same idea can give different verdicts because discovery and screening differ between runs (DF-T9: 3 of 5 stable). Never report a live demo as an experimental result.

---

## 7. What to build next (in this order)

### 7.1 RC-T07 layer 4: the Engine 3 real-data audit (no model calls)

Run the Engine 3 evaluation read-only on a **copy** of a finished live job database. Record the results in [003 verification](specs/003-research-comparison/verification.md). This closes Engine 3. See [003 tasks](specs/003-research-comparison/tasks.md) (RC-T07). Make a fresh live run first, because `.local/` runs are not in the repository.

### 7.2 Decide on the `source_documents` migration (owner decision)

`source_documents` keeps **one document per study** (primary key: session, job, study). An abstract-only study therefore cannot be upgraded to full text later. Two items need this change:

- **DF-T11** (proposed) would fetch the decisive study's full text after the decision, check it and record a new corpus version. In DF-T9 it applies to 2 of 10 runs (1b, 3b). It is the main path from *abstract tier* to *verified* verdicts.
- **Engine 5** needs it to re-read old studies.

This is a shared SQLite migration. Write the spec and plan amendment and get the owner's approval. Test the migration on a fresh database and on a copy of a live one. The recommendation is to do it once, together with Engine 5.

### 7.3 Engine 5: evidence verification (the critic)

Read the **decision-first amendment** at the top of the [Engine 5 spec](specs/005-evidence-verification/spec.md) first (EV-A..EV-F, approved 2026-12-12), including "Facts the implementer needs".

- Engine 5 is an **opt-in command** run after the fast path (for example `python -m research_gap.verification`). The verdict never waits for it.
- Its input is the stored `GapDiscoveryResult`: the first `CandidateRevision`s with their `GapMetadata`, the `corpus_id` and `final_snapshot_id`.
- The budget is at most 16 Luna calls and about 8 minutes for 2 rounds (8 calls per round, EV-I). The live probe and stability runs (**EV-T11**, 2026-12-12) fixed them unchanged: at most 6 calls a round and 12 a run were used, in 115–356 s.
- Before coding, read the [planning review](specs/005-evidence-verification/spec.md#planning-review-2026-12-12). Findings F1–F7 show where the shortlist-only readers, the per-strategy ledger and the study IDs would break Engine 5. Rules EV-G–EV-N say how to handle them. Every task has a folder under `specs/005-evidence-verification/tasks/` with `task.md` and `evaluation.md`.
- It reuses fast-path parts (providers, sentence screening, selective full text, indexer, on-demand reader, Engine 3 rebuild). Do not build new ones.
- 20 study slots remain (45 − 25), exactly 2 rounds of 10.
- A `Decision` on abstract evidence alone is labelled abstract tier (EV-E).
- Constraint: `AcquisitionService.run` admits only discovery-shortlist studies, up to 25. `repository.admit(limit)` supports 45, so Engine 5 needs a way to admit critic hits. *Done in EV-T04:* `AcquisitionService.run_studies`.
- **Run it** after the fast path, with the same environment (`RG_ENGINE2_SETTINGS`, `RG_EMBEDDING_MODEL`/`RG_EMBEDDING_REVISION`, the provider keys):
  `python -m research_gap.verification --database DB --session-id S --job-id J --storage DIR --vector-path DIR [--rounds 1|2]`.
  Progress is printed as JSON lines on stderr, and the `VerificationResult` as JSON on stdout. Re-running replays it with 0 calls. Code: `src/research_gap/verification/` (`workflow.py` is the controller).
- Tasks EV-T00..EV-T11 are in [005 tasks](specs/005-evidence-verification/tasks.md). The acceptance traces are `edge-latency-v1`, where `gap-v1` flips to `reject` on `expanded-v2`, and the new dataset `engine5-critic-v1` (EV-T02).

### 7.4 Workflow orchestration → backend API → frontend

- **[Workflow orchestration](specs/platform/workflow-orchestration/spec.md)** (WO-T01..T05): one worker mode (`--full`) that wraps `run_fast_path` and then Engine 5. One budget ledger aggregates the stages without reserving twice. `--fixture` and `--discover` must keep working.
- **[Backend API](specs/platform/backend-api/spec.md)** (BA-T01..T05): a session-scoped `DashboardReport` that carries the `DecisionResult`, plus citation trace endpoints and a config view that leaks no keys.
- **[Frontend](specs/platform/frontend/spec.md)** (FE-T01..T07): a React + TypeScript dashboard in `frontend/`. It shows the verdict first, then the gaps, the evidence drawer and coverage.

### 7.5 Open acceptance items

- Engine 2 production acceptance on fresh papers ([002 verification](specs/002-research-understanding/verification.md)).
- [Controlled evaluation](specs/platform/evaluation/spec.md) (Milestone 9): four systems under matched budgets. Keep it strictly separate from live demos.

---

## 8. First-day checklist

1. Read this guide, [AGENTS.md](AGENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md) and the [decision-first spec](specs/platform/decision-first/spec.md).
2. Set up `.venv`, install, and run the offline suite: `Ran 676 tests — OK (skipped=4)`.
3. Set up OmniRoute and `.env`, then run one live job on a public topic (section 3) and replay it to see the zero-call path.
4. Read the [DF-T9 results](specs/platform/decision-first/verification.md) to see real outputs and their limits.
5. Pick up section 7.1, then raise the section 7.2 decision with the owner.

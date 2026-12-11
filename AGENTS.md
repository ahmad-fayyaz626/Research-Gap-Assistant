# Instructions for coding agents

## Before changing a module

- Read [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) for the current status, run commands, code map, storage keys and the ordered next tasks. Work one task ID at a time through the spec → tests → code → `verification.md` loop described there.
- Read [ARCHITECTURE.md](ARCHITECTURE.md) for approved behavior and [ROADMAP.md](ROADMAP.md) for dependencies. The original diagram ([image.png](image.png)) and blueprint ([Research_Gap_Assistant_Agentic_Architecture_v2.pdf](Research_Gap_Assistant_Agentic_Architecture_v2.pdf)) are design history; resolve conflicts using [ARCHITECTURE.md](ARCHITECTURE.md) and subsequent explicit project decisions.
- Never start coding against a placeholder `README.md` alone. Before implementing or modifying a module, ensure its folder under [specs/](specs/README.md) has a concise, accurate `spec.md`, `plan.md`, `tasks.md`, and `verification.md` checklist capturing observable outcomes, inputs/outputs, failure cases, and acceptance checks.
- Seek project-owner approval before changing a major architecture decision, evidence policy, provider scope, or experimental control. Keep routine implementation choices within the module, and update the affected canonical document whenever a decision changes.

## Repository layout and shared boundaries

- Keep authoritative Python code in `src/research_gap/`, tests in `tests/`, frozen datasets and review rubrics in `evaluation/`, and specs in `specs/`. Frontend dashboard code belongs in `frontend/`. Do not place new backend code inside the legacy empty `backend/` scaffold directory unless the repository layout is explicitly reorganized.
- Keep API handling, job execution, storage, provider/model adapters, and research logic separate within the modular monolith. Use the local stack and enforce one active analysis at a time.
- Coordinate edits to shared files—[contracts.py](src/research_gap/contracts.py), `src/research_gap/jobs/`, [pyproject.toml](pyproject.toml), SQLite schema migrations, and shared fixtures—through one integration change at a time. Keep existing fixture and discovery modes backward compatible, and verify SQLite migrations on both a fresh database and an existing schema copy.

## Implementation rules

- Scope every research artifact, retrieval, and API read/write to its `session_id` (and `job_id` where applicable). Maintain stable study, paper-version, document, and passage identities. A recognized preprint/publication pair contributes one study to counters and evidence support.
- Make stage writes replay-safe. Reserve shared budget in SQLite before external dispatch, and record unresolved in-flight attempts before any bounded retry. A retry or worker restart must preserve completed artifacts, study counts, decisions, and budget charges without duplication. Record failed attempts and incomplete coverage separately.
- Treat user ideas, provider responses, PDFs, download redirects, and retrieved passages as untrusted data. Enforce bounded request sizes, timeouts, and legally accessible content. Keep credentials and raw private inputs out of files and routine logs, and document what any configured model receives.
- Follow the architecture's evidence policy for extraction, graph edges, and decisions: keep source availability separate from parsing status, distinguish `unreported` from `insufficient_evidence`, preserve unknowns, source limitations, and counterevidence, and validate both citation identity (study, document version, page/abstract location, and character offsets) and claim support.
- Enforce global budgets in application logic (`25` initial studies, up to `5` candidate gaps, `2` critic rounds of up to `10` new studies each, `45` unique attempted studies total, plus call/token/time bounds). Record model identity, usage, elapsed time, and estimated cost where available. Keep model and discovery adapters replaceable and embeddings local.

## Before marking work complete

- Use Python's standard-library `unittest` runner consistent with [pyproject.toml](pyproject.toml) and `tests/` (do not introduce `pytest`-only dependencies unless the project intentionally adopts it). Run the offline regression suite from the repository root in PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

- Run the feature's acceptance checks through its normal entry point (CLI, FastAPI + worker, or workflow runner). Prefer deterministic fixtures covering a known counterexample, unavailable or partial evidence, and replay after interruption where relevant.
- Update the module's `verification.md` with exact commands run, tested scope, pass/fail results, and remaining limitations. Keep live-provider demonstrations strictly separate from controlled experimental runs.

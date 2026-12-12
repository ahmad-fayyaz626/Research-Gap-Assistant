# Research Gap Discovery Assistant

A single-user, local AI course project for investigating possible research gaps in AI and Computer Science. A researcher enters an idea, examines what the selected literature establishes, and sees how each proposed gap fares when the assistant actively searches for counterexamples. A retained gap is a conclusion about the examined corpus at a recorded search date. Worldwide novelty remains unknown.

## What a run delivers

1. A ranked set of studies from OpenAlex, CORE, and arXiv, with publication details, access status, and separate counts of attempted and successfully analysed studies.
2. A comparison matrix and knowledge graph linking paper-level findings to identifiable passages.
3. A dashboard with candidate gaps, suggested research questions, supporting and conflicting evidence, revisions, decisions, and coverage limitations. The researcher can follow a claim back to the cited version of the paper.

The default run selects about 25 initial studies and proposes up to five gaps. The critic shares a limited search budget across all candidates. English-language research is the initial evaluation scope. User-supplied dates are preserved, with no default publication-year cutoff.

## Course deliverables

The project delivers both the dashboard and a controlled comparison of four systems: basic LLM, standard RAG, fixed sequential workflow, and adaptive agentic workflow. The primary experiment tests whether adaptive decisions improve gap assessment at a comparable resource budget. Team members label examples and review results independently where feasible. The design uses pretrained models and local embeddings. It requires no custom model training.

## Project status and documents

The [spec index](specs/README.md) maps each of the five engines to its numbered folder and shows where their supporting work belongs.

Engines 1–4 are implemented (2026-12-12). After a discovery job, one command runs the [decision-first fast path](specs/platform/decision-first/spec.md): screening, selective full text, comparison, a novelty verdict with a quoted counterexample or gap candidates, and up to five grounded literature gaps. It takes about six minutes and at most 18 Luna calls. Engine 5 (evidence verification) is implemented as an opt-in command after the fast path; its EV-T13 live validation is pending. The unified worker, the API read layer and the dashboard are next. **New developers: start with [HANDOVER.md](HANDOVER.md).** Start with the [current architecture diagram](image.png), [Engine 2 developer handoff](specs/002-research-understanding/developer-guide.md), and [environment template](.env.example).

### Start here as a teammate

**New to the project?** Read the [developer guide and handover](DEVELOPER_GUIDE.md) first. It covers setup, running a live job, the code map, the rules, the spec-driven workflow with AI coding agents, and the ordered next work.

1. Open the README on the shared `team/integration` branch. Read the [approved architecture](ARCHITECTURE.md) for the handoff between engines, the [roadmap](ROADMAP.md) for dependencies, and the [repository rules](AGENTS.md) before editing.
2. Open your engine in the [spec index](specs/README.md). Read its `spec.md`, `plan.md`, `tasks.md`, and `verification.md`. Confirm the inputs you receive and the outputs the next teammate expects before starting implementation.
3. Create your feature branch from the latest `team/integration`. Review shared contract and fixture changes together, then merge feature PRs into `team/integration` for combined testing. The tested integration branch goes to `main` through a separate PR.

Start with the [Milestone 1 walkthrough](specs/000-research-foundation/verification.md). It shows how to run the shared data checks and what the job runner teammate can build on next.

[Milestone 2](specs/000-local-job-lifecycle/verification.md) shows how to start the local API, submit a job, and run the separate fixture worker. It includes the restart test and the handoff to research discovery.

[Milestone 3 verification](specs/001-research-discovery/verification.md) records the implemented discovery engine, test results, and remaining live checks. The [Engine 1 API guide](specs/001-research-discovery/api-guide.md) shows teammates how to test in Postman and pass the shortlist to document acquisition and Engine 2.

The approved project baseline is [ARCHITECTURE.md](ARCHITECTURE.md). Each module starts with a feature specification, implementation plan, and task list. For the course demo, follow one candidate from a cited passage through a counter-search to the critic’s decision.

- The [Engine 1 specification](specs/001-research-discovery/spec.md) defines discovery across OpenAlex, CORE, and arXiv. Its [plan](specs/001-research-discovery/plan.md) and [tasks](specs/001-research-discovery/tasks.md) describe the proposed implementation and acceptance checks.
- [Roadmap](ROADMAP.md) orders implementation by dependency and gives an acceptance check for each milestone.
- [Agent instructions](AGENTS.md) describe how to make and verify repository changes.

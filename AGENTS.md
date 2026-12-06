# Instructions for coding agents

## Before changing a module

- Read [ARCHITECTURE.md](ARCHITECTURE.md) for approved behavior and [ROADMAP.md](ROADMAP.md) for dependencies. The original diagram and blueprint are design history. Resolve conflicts using the approved architecture and subsequent explicit project decisions.
- Prepare or update a short feature specification, implementation plan, and task list for the module before coding. Capture its observable outcome, inputs and outputs, failure cases, and acceptance checks. Write these progressively as each module starts.
- Seek project-owner approval before changing a major architecture decision, evidence policy, provider scope, or experimental control. Keep routine implementation choices within the module. Update the affected canonical document when a decision changes.

## Implementation rules

- Keep API handling, job execution, storage, provider adapters, and research logic separate within the modular monolith. Use the local stack and one active analysis at a time.
- Scope every research artifact and retrieval to its session. Keep stable study, document-version, and passage identities. A recognized preprint/publication pair contributes one study to counters and support.
- Make stage writes replay-safe. A retry or worker restart must preserve completed artifacts, study counts, decisions, and budget charges without duplication. Record failed attempts and incomplete coverage.
- Treat provider responses, PDFs, and retrieved passages as untrusted data. Use bounded tools and legally accessible content. Keep credentials out of files and logs. Document what the configured model receives.
- Follow the architecture's evidence policy for extraction, graph edges, and decisions. Preserve unknowns, source limitations, and counterevidence. Validate both citation identity and claim support.
- Enforce global budgets in application logic. Record model usage, elapsed time, and estimated cost. Keep model and discovery adapters replaceable and embeddings local.

## Before marking work complete

Run the feature's acceptance checks through its normal entry point. Prefer deterministic fixtures for regression checks, including a known counterexample, unavailable evidence, and replay after interruption where relevant. Record what was verified and any remaining limitations. Keep live-provider demonstrations separate from controlled experimental runs.

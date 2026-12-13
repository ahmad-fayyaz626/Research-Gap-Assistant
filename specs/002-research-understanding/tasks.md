# Engine 2 — Build and merge order

Assign an owner and a reviewer before each PR. Keep the [plan](plan.md), [requirements](spec.md), and [verification checks](verification.md) open as you work.

| PR | Owner | Depends on | Ready to merge when |
| --- | --- | --- | --- |
| RU-T01 · Shared handoff | Engine 2 owner, reviewed by acquisition and comparison owners | Team review of SPEC-002 | Agree on ID ownership, source scope, status vocabulary, profile shape, and one fixture with expected output. Both producer and consumer validate the same fixture. Merge this to `main` before coding against it. |
| RU-T02 · Scoped retrieval adapter | Milestone 4 owner | RU-T01 | The real index returns citations that resolve to the correct source. Expanded retrieval stays within the same paper version. Failed parse/index and abstract-only cases report coverage correctly. |
| RU-T03 · Extract and verify one paper | Engine 2 owner | RU-T01 | Using fake retrieval and model adapters, produce all six fields, validate source identity and claim support, and handle an unknown. Run the focused tests independently of Milestone 4. |
| RU-T04 · Fallback and failure handling | Engine 2 owner | RU-T03 | Recover a seeded fact missed by initial retrieval. Exercise invalid model output, untrusted text, wrong-version citations, exhausted budgets, and metadata-only inputs. |
| RU-T05 · Save profiles safely | Engine 2 owner with database reviewer | RU-T03 | A failed commit leaves no half-published profile. Restart preserves committed outputs, usage, and unique-study counts. Review shared schema changes before wiring them into the worker. |
| RU-T06 · Wire the worker once | Integration owner | RU-T02, RU-T04, RU-T05 | A normal worker run processes a frozen discovery handoff, publishes scoped profiles, and preserves partial coverage. Existing discovery and fixture runs still pass. Engine 3 owner signs off on the example output. |
| RU-T07 · Verify and hand off | Engine 2 reviewer | RU-T06 | Record unit, integration, restart, and offline end-to-end results. Review evidence correctness and completeness on labeled examples. Team approval closes the milestone. |

RU-T02 and RU-T03 can run in parallel after RU-T01. Agree on the owner of each shared file before anyone edits it. Use a separate branch for the Engine 2 work and integrate it through the PRs above. Do not rewrite teammate branches or resolve a shared-contract conflict by dropping either side's behavior.
## Hybrid understanding acceptance

- Independently score the original pilot, then compare batched and individual verification using the same claim-evidence pairs.

- Implement scoped A/B/C analysis, deterministic batch and claim identities, and durable strategy budgets.
- Reuse OmniRoute transport and exercise configuration, finish status, served identity, and billing accounting with mocked responses.
- Verify the worker path and replay against offline fixtures before requesting a live pilot.

- Add the preliminary workflow and read interface. Exercise multi-paper batching, missing abstracts, citation isolation and replay using an offline gateway fixture.

- Step 1 implements profile evidence metadata, the principal-result slot and first-call verification priority. Later steps require separate approval.

- Step 2 exposes the read-only version-bound handoff and adds a version-isolation test.

## Decision-first amendment (approved 2026-12-11)

- DF-T2: sentence-reference screening (`screening_v3`), ranked 12-study subset, bounded concurrent dispatch and decisive full-text acquisition. Pass conditions are in the [decision-first task list](../platform/decision-first/tasks.md).

Test observed 1687-token response, over-limit rejection and replay. Confirm that screening limits do not change other stages.

Check the saved plant run, cold-start pacing, replay, oversized inputs, invalid plan, counterexample, unavailable providers, query caps and UI. Keep controlled fixtures separate from live jobs.

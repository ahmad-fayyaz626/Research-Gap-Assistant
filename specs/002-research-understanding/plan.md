# Engine 2 — End-to-end implementation plan

**Status:** Implementation approved with separate stages for PyMuPDF document processing, local ChromaDB passage indexing and retrieval, and paper analysis with deterministic mock model responses.

The approved offline comprehensive and hybrid extraction strategies are documented in the [architecture amendment](hybrid-understanding-amendment.md) and [implementation and evaluation plan](hybrid-understanding-plan.md). Live inference requires separate approval.

Start at the handoff. Agree on which document and passages Engine 2 will receive and which verified profile Engine 3 will receive. Once that contract and its fixture are merged, the analysis work can proceed against a fake retriever while the Milestone 4 code catches up.

## 1. Where Engine 2 fits

```mermaid
flowchart LR
    D["Engine 1<br/>Ranked studies"] --> A["Milestone 4<br/>Acquire, parse, chunk, and index"]
    A --> R["Engine 2<br/>Retrieve passages within one paper version"]
    R --> X["Extract six research fields"]
    X --> V["Validate citation and claim support"]
    V -->|"Missing evidence and budget remains"| R
    V -->|"Validated facts and explicit unknowns"| S["Save profile and coverage"]
    S --> C["Engine 3<br/>Compare studies"]
```

[Document processing](document-processing/README.md) and [RAG](rag/README.md) live under this folder as separate Milestone 4 work packages. SPEC-002 covers Engine 2 analysis and its handoffs. Follow the [roadmap](../../ROADMAP.md) and verify those prerequisites before integrating the real Engine 2 worker.

## 2. Contracts to agree on first

Names for new DTOs are proposals. Existing shared types keep their names and behavior.

| Boundary | Data to pass | Contract owner |
| --- | --- | --- |
| Engine 1 → acquisition | Read `DiscoveryResult.selected`. Keep each `RankedStudy.id`, the exact `Record.version_id`, and available `locations`. A scored version is the version used for ranking and may differ from the version ultimately acquired. Record that difference. | Engine 1 owns its output. The acquisition owner maps it to source records. |
| Acquisition → analysis | Provide session ID, job ID, study ID, acquired paper version ID, document ID, source availability, parse status, index readiness, and the source/corpus snapshot examined. If no content can be used, send the availability and reason. | Acquisition and retrieval owners supply these fields. Engine 2 validates them against stored membership. |
| Retrieval → analysis | A paper-scoped operation receives session, study, version, document, field query, and limit. It returns ordered passage references, any supported section information, and a coverage or error outcome. Use the same scope for expanded retrieval. | Retrieval owner implements the port. Engine 2 owns field queries and fallback policy. |
| Analysis → Engine 3 | Publish a proposed `PaperProfile` containing session, job, study, acquired version, document, profile status, per-field `Extraction` records, examined passage references, evidence-check outcomes, and source coverage. Include model and analysis configuration versions for reproducibility. | Engine 2 publishes validated results. Engine 3 consumes them without reinterpreting missing fields as facts. |

Use [shared contracts](../../src/research_gap/contracts.py) for `SourceDocument`, `Passage`, and `Extraction`. Use [Engine 1 contracts](../../src/research_gap/discovery/contracts.py) for its input to the acquisition stage. A stored passage resolves through document ID to the exact version. With the current `Passage` contract, pages are one-based, `page=None` means abstract, and offsets are start-inclusive and end-exclusive into the stored source text. Preserve that mapping. Engine 2 profiles can refer to these IDs instead of duplicating page text.

Agree on these details in the first PR:

1. How acquisition identifies the chosen version and source snapshot when several versions are available. Engine 2 receives the choice and asks for an explicit new input to analyze a different version.
2. The paper-scoped retrieval port and a frozen JSON/reference fixture that both sides can read. Include one direct hit and one field that requires fallback.
3. The serialization format and required fields for the profile, along with how a run exposes an unavailable or partial profile.
4. Proposed pilot limits for passage count, model calls, retries, tokens, and elapsed time. Start with at most one evidence broadening attempt per field, conditional on the shared budget. Keep numerical ceilings configurable and calibrate them on the pilot.

## 3. Build one paper from start to finish

1. **Check scope and availability.** Resolve IDs against storage before reading passages. A full-text/parse failure may still have an abstract from that exact version. Record the fallback explicitly. With metadata only, save a coverage outcome and call no extraction model.
2. **Retrieve for each field.** Use a field-specific query for problem, methods, datasets, metrics, findings, and limitations. Take the passage IDs and retrieved text from the scoped port. Keep a record of what was examined and of any retrieval failure.
3. **Extract a structured proposal.** Give the model the field and allowed passages. Ask for a short value and cited passage IDs, or an explicit unknown. Treat passage text as untrusted input. The model proposes data. Application code owns all tool selection, limits, and actions.
4. **Verify a claim in two steps.** Resolve the citation to the correct session, study, version and document, then compare the quoted span to the stored page or abstract. Separately assess whether the text supports the proposed statement or explicit negative. A valid span may still be irrelevant to the claim. Make support assessment replaceable and test it against human labels. If support cannot be established, leave the field unknown. Log the reason and keep conflicting passages available for review.
5. **Try a scoped fallback when useful.** Broaden retrieval or inspect relevant sections of the same version, then verify any new claim again. Stop when evidence is sufficient, there is no useful new material, or the budget ends. A missed top result is insufficient evidence. Use `unreported` only when the reviewed source material justifies that narrower judgment and the examined IDs are saved.
6. **Commit the profile and coverage.** In SQLite, atomically save validated fields, profile outcome, and the stage checkpoint or equivalent reference. Use stable keys that include the run and exact source identity. Record extraction configuration separately so a deliberate new analysis can be distinguished from a restart. Reserve shared budget before model calls. Record potentially charged interrupted attempts. A committed field or profile must be reused on retry without duplicating usage.
7. **Pass the result downstream.** Report full-text and abstract-only outcomes separately. A profile with at least one validated content-level extraction can be counted as analyzed while still listing unknown fields. Metadata-only or all-unknown results retain coverage information and do not count as successful analyses. Count each successful study once per job even if more versions are later analyzed.

There are no new model-provider commitments here. The [model adapter](../../src/research_gap/understanding/model.py) reads labeled mock proposals, and a second adapter checks separate support labels. The model interface receives the field, bounded retrieved passages, and limits. The mock makes no network calls. A future live model and its data flow require a separate decision.

## 4. Planned implementation paths

| Path | Owner and purpose |
| --- | --- |
| `src/research_gap/understanding/contracts.py` | Engine 2. Analysis request, field vocabulary, profile, and narrow retrieval/model interfaces. |
| `src/research_gap/understanding/engine.py` | Engine 2. Per-paper analysis, per-field retrieval, fallback, and status decisions. |
| `src/research_gap/understanding/evidence.py` | Engine 2. Citation resolution and claim support checks as separate operations. |
| `src/research_gap/understanding/model.py` | Engine 2. Structured extraction adapter and prompts behind a replaceable interface. |
| `src/research_gap/understanding/repository.py` | Engine 2. Profile persistence and replay. Shared database hookup is a separate integration change. |
| `tests/understanding/` | Engine 2. Field, evidence, fallback, budget, restart, and handoff tests with frozen sources. |
| Future acquisition and RAG modules | Milestone 4 owners. Download, parse, index, and implement the agreed retrieval port. |

These are intended paths. Create only the files a task needs.

## 5. Keep the merge predictable

- **Agree on the smallest shared change first.** Merge the contract and fixture PR to `main` before starting independent implementations. Use their exact IDs and shape in both lanes. A contract change needs both owners to review the updated fixture before either side implements it.
- **Give each branch separate files.** Your teammate owns `understanding/` and its tests. Engine 1 work stays in `discovery/` and its tests. Milestone 4 owns acquisition and RAG. Consume interfaces across those boundaries.
- **Give shared files one integration owner.** Coordinate changes to `src/research_gap/contracts.py`, `src/research_gap/jobs/`, the SQLite schema, `pyproject.toml`, and shared fixtures through one PR at a time. Keep the API response and discovery output backward compatible. Add schema changes that can run against an existing local database. Test initialization on both a fresh database and a copy of the previous schema.
- **Merge in dependency order.** Contract and fixture first. Engine 2 core and Milestone 4 adapter can proceed separately once the contract is on `main`. Then merge the real retrieval and persistence adapters, followed by one worker integration PR. Keep the current fixture and discovery modes available during the transition.
- **Update from main before review.** Bring current `main` into the feature branch, resolve any overlap with its author, and rerun the full offline suite before merging. Include the base revision, tests, and any shared-file changes in the PR description. This reduces merge conflicts and catches contract drift that Git cannot detect.

See [tasks.md](tasks.md) for the ordered PR slices and [verification.md](verification.md) for the checks that gate the handoff.

Screen the available abstracts with the existing model adapter and SQLite call ledger. Check each returned citation against the exact frozen abstract. Report screened, unavailable and unresolved profiles. Reuse the acquisition and indexing entry points for full text and the existing verified workflow for deep review.

Step 1 adds field evidence metadata and the principal-result slot to the existing profiles. Check old checkpoints, explicit unknowns, independent question annotations, and a one-call verification budget that goes to the principal result.

Step 2 joins the saved screening, acquisition, index and verified profiles by job, study and exact version. Exercise the handoff with two versions of a study, where only one has verified claims.

Reserve 2048 output tokens per standard five-paper screening request in the targeted dashboard profile only. Preserve smaller explicit limits, original controls and replay settings.

Restore dispatch history before concurrent screening. Compact repeated quote context before giving up on a large decision. In interactive verification, bound plan retries and persist revision-specific fallback counter queries with the plan. Display assessment failures and actual search coverage.

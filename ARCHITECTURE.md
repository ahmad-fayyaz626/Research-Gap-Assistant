# Approved architecture

This document is the project baseline. [image.png](image.png) shows the engine boundaries and planned downstream work. The original blueprint is design history. The [developer handoff](specs/002-research-understanding/developer-guide.md) covers setup, operation, and Engine 3 integration.

**Status (2026-12-12).** The local job API, the discovery worker and Engines 1–5 are implemented.
- **How the engines run.** Engines 2–4 run as the decision-first fast path, a CLI started after a completed discovery job. Engine 5 is a separate opt-in CLI run after the fast path (branch `feature/engine-5`).
- **Open validation.** Engine 2 production acceptance, the Engine 3 real-data audit and the Engine 5 EV-T13 live validation are open.
- **Not started.** The unified worker, the API read layer, the dashboard and the controlled experiment.
- **Handover.** [HANDOVER.md](HANDOVER.md) is the developer handover.

### Implementation status (2026-12-12)

| Engine or stage | Implemented | Pending validation or acceptance |
| --- | --- | --- |
| Job lifecycle (FastAPI, SQLite, worker) | Yes | None |
| 1 · Discovery | Yes | None |
| Document processing and indexing | Yes | None |
| 2 · Research understanding | Yes (screening, on-demand checks, opt-in comprehensive reading) | Production acceptance on fresh papers |
| 3 · Research comparison | Yes | Real-data audit (RC-T07 layer 4) |
| 4 · Gap discovery | Yes, on the decision-first fast path | DF-T11 (full-text verification of the decisive study) is proposed and needs the `source_documents` migration |
| 5 · Evidence verification | Yes (EV-T00 to EV-T13: critic rounds, counter-search, evidence adjudication, gap-form and consistency rules, rule-set pinning, study-label maps) | EV-T13 live validation (Parts A and B, [HANDOVER.md §7](HANDOVER.md#7-pending-ev-t13-live-validation-parts-a-and-b)) and the merge review |
| Unified worker, API read layer, dashboard, controlled experiment | No; the specs are ready | — |

**Decision-first path (approved 2026-12-11, budget amended 2026-12-12).** The default analysis answers whether the idea leaves a gap, within about six minutes and at most eighteen Luna calls after discovery. It screens the abstracts of the 12 top-ranked studies and compares them, labelling abstract evidence as such. It then decides and verifies only the evidence that decides the answer. Whatever the verdict, it then proposes up to five grounded literature gaps for Engine 5. Eight of the eighteen calls are reserved for those gaps. Comprehensive reading is opt-in. [Decision-first specification](specs/platform/decision-first/spec.md)

## Shared model selection

For a new run, `RG_REASONING_MODEL` selects a single direct OmniRoute ID, either `chatgpt/gpt-6-luna` or `chatgpt/gpt-6.1-sol`. It overrides the discovery list and the downstream model field. Use the same setting in each process and restore the original configuration for replay. With the override unset, existing per-engine configuration applies. Engine 3 comparison and local embeddings are independent of this setting.

The Luna limits below apply equally to Sol. Use an included connection with paid routing and gateway fallback disabled. The client checks the returned model and token counts. A successful response alone cannot establish the connection's billing terms. See the [matched diagnostic](specs/platform/model-routing/verification.md).

## Runtime and data ownership

FastAPI accepts a research idea and constraints, persists the session and queued job in SQLite, and returns their IDs. One local worker runs discovery, with LangGraph coordinating discovery decisions. Engine 2 runs as explicit stages against the completed job in the same repository. Its mutating stages share the local worker lock. The planned React and TypeScript dashboard will submit and poll jobs through the API.

| Component | Responsibility |
| --- | --- |
| SQLite | Authoritative job state, checkpoints, session membership, provider records, document and passage identities, extractions, graph relationships, candidate revisions, decisions, budgets, and usage. Derived per-paper FTS5 indexes provide BM25 rankings over committed passages. |
| Local document storage | Permitted source files and extracted text with version and location mappings. |
| Persistent ChromaDB | Session- and paper-scoped passage retrieval using local Sentence Transformers embeddings. Rebuildable from the stored sources and index configuration. |
| NetworkX | Engine 3 typed evidence graph, backed by the same evidence records as the comparison matrix. |
| Provider adapters | Discovery uses OpenAlex, CORE, and arXiv adapters. Engine 2 uses the shared OmniRoute client through its structured inference adapter. The fast path and critic share the same included-plan selection. |

All research data is associated with a session ID, directly or through an explicit membership record. A job identifies one execution. Keep job execution, storage interfaces, and application logic separate. The first release assumes a local single user and requires no external queue, database server, object store, or authentication service.

## Workflow and engine contracts

| Engine or stage | Input → action → output |
| --- | --- |
| **1. Discovery** | Idea and explicit constraints → planner generates and revises queries within budget → provider adapters return source IDs, queries, dates, metadata, access locations, and search outcomes. New runs use OpenAlex, CORE, and arXiv within one budget. Continue with available providers after a source failure and report coverage per source. Deduplicate the pooled results and rank by relevance to select about 25 unique studies. A shortlisted study whose records carry an arXiv ID but no arXiv record gains arXiv's own record, fetched for all such studies in one lookup (RD-12). Use English for initial evaluation and apply only user-specified date constraints. |
| **Document processing and indexing** | Selected studies → acquire permitted PDFs or record abstract/metadata availability → validate native PyMuPDF text by physical page and region → conditionally recover unresolved regions with PyMuPDF4LLM when installed → commit immutable accepted text and explicit coverage → chunk by token offsets and index. Preserve parser revisions, source geometry, exact offsets, and historical citations. [Adaptive document processing amendment](specs/002-research-understanding/document-processing/architecture-amendment.md) |
| **2. Research understanding** | Screen the scored-version abstracts of the 12 top-ranked studies in concurrent groups of up to five for problem, methods, datasets, metrics, findings, limitations, and a principal result; the model cites sentence numbers and the exact quote is taken from the abstract. Acquire full text for the top-ranked screened studies until three full-text documents exist; commit the others from their abstract. Use bounded on-demand evidence for the questions that decide the answer. Comprehensive field-centric reading is an opt-in escalation. Persist evidence and expose version-bound readiness and field states through `PaperHandoff`. |
| **3. Research comparison** | Engine 2 handoff and cited claim records → normalize labels while preserving originals → build a comparison matrix and typed graph. Factual edges require model-verified claims with resolving citations. Abstract screening observations with resolving abstract spans form a separate, labelled `abstract_stated` tier: claim-level cells and edges only, never labels, support counts, conflicts or established gaps. Count distinct studies when aggregating support. Validate every gap evidence use through `PaperHandoff.validate_gap`. |
| **4. Gap discovery** | Idea, matrix and graph → one decision: **not novel** with a quoted counterexample, **gap candidates** (at most three, each with evidence, rationale and a research question), or **insufficient evidence** → targeted on-demand verification of the decisive studies → final tiers. Then, whatever the verdict, **literature gaps**: grounded signals (author-reported limitations, corroborated explicit missing evaluations, conflicts) → up to 5 scoped candidates with a research question, two-step validation (citations, then quote support) and qualitative strength → `CandidateRevision`s for Engine 5. Label author-reported limitations and analyst inferences. Empty cells alone cannot establish an unresolved problem. |
| **5. Evidence verification** | Candidates → critic searches for both supporting and disconfirming studies → pass new studies through the same acquisition, indexing, and extraction stages. Update the corpus and graph, then reassess existing candidates against new evidence. Store the claim revision, evidence on both sides, decision, and corpus version examined. Approved 2026-12-12: it runs as an opt-in command after the fast path, with its own Luna budget ([Engine 5 amendment](specs/005-evidence-verification/spec.md#decision-first-amendment-approved-2026-12-12)).
- **Rounds.** As built, each of at most 2 rounds makes 1 critic plan call, then the counter-search with up to 10 new studies through the shared pipeline, then a reassessment call. The budget is at most 16 Luna calls and 8 per round.
- **Adjudication (EV-O, amended by EV-T13).** Every `reject` and `retain` is checked against its quotes in the same budget. A retain must also state a gap: an author-reported limitation, an explicitly stated missing evaluation, or a conflict between 2 distinct studies. A decision that is not upheld fails closed to `uncertain`.
- **Rule sets.** Each run pins its adjudication rule set, so recorded runs replay under their original rules with zero calls. |
| **Reporting** | Assemble stored results into the dashboard. Show papers, access and analysis coverage, matrix, graph, gaps, research questions, supporting and conflicting passages, revision history, search date, and usage. Label partial runs. Assess evidence qualitatively. Numerical novelty weights and thresholds require experimental calibration. |

The planner, paper analyst, gap reasoner, and critic have distinct decision responsibilities and can share an LLM. Their observations can change the next query, passage request, or claim revision. A deterministic controller checks requested tools, session scope, remaining resources, and allowed transitions. Downloading, parsing, indexing, and accounting are ordinary services.

## Evidence, identity, and coverage

- Keep source availability (full text, abstract only, metadata only), parsing, index readiness, and examined coverage separate. A partial PDF can contribute independently accepted regions. A field affected by unresolved extraction remains insufficiently evidenced unless accepted text supports a claim.
- Research-field search excludes confidently identified bibliography passages before either search applies its candidate limit. The bibliography remains in canonical storage and can still be cited or inspected through explicit source review.
- The default policy combines deterministic field-aware queries, local BGE Small dense retrieval in ChromaDB, and SQLite FTS5/BM25. Filter by session, job, study, version, document, and corpus. The pinned tokenizer uses a 400-token passage cap and 50-token overlap with a separate check for special tokens. Keep the locked ranking and ChromaDB cosine settings. MiniLM reranking and batched semantic verification are disabled by default. [Retrieval lock](evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json)
- An on-demand request sends up to 12 ranked passages per iteration and fitting same-page context, including continuations. The default budget is three calls and two iterations on one named paper. A claim can cite multiple passages.
- Comprehensive field-centric reading is an opt-in escalation path and is not part of the decision-first path. The approved A/B/C evaluation compares retrieval-first, comprehensive canonical-text batches, and comprehensive reading with targeted RAG. The strategies retain their own evidence and usage records. [Hybrid understanding amendment](specs/002-research-understanding/hybrid-understanding-amendment.md)
- Record explicitly supported facts and explicitly negative statements with their passages. For an unknown field, distinguish information unreported in the examined material from insufficient retrieved evidence. Preserve what was examined. An abstract supports only what it explicitly states. Metadata-only records contribute bibliographic information and coverage.
- A factual extraction, graph edge, or gap rationale must trace to an identifiable passage. Citation resolution checks study, version, source location, offsets, and exact text. Support verification checks numbers, explicit comparators, scope, and metric terms before individual semantic verification. Each fully supported clause needs an exact cited substring and its applicable qualifier. The on-demand verifier can retry one evidence-anchored narrowing within budget. Partial and unresolved claims remain available for audit and do not enter the verified claim count.
- Treat abstract evidence and gaps with one supporting claim as tentative. A *not novel* verdict resting on abstract evidence is labelled as such until an on-demand check verifies the counterexample in full text with a claim that confirms what the check asked (amended 2026-12-12). An established gap requires fully supported claims from at least two distinct studies and passing handoff validation. Unknown fields supply no evidence of absence. Show each contributing claim with its exact quote and physical page or explicit abstract location. [Engine 3 consumer rules](specs/003-research-comparison/spec.md#engine-3-gap-evidence-boundary)
- Merge recognized preprint and published versions under one study ID while retaining provider IDs, publication type, peer-review status when known, and the precise version cited. A version with exactly the same normalized title and the same set of author surnames, and no conflicting DOI or arXiv ID, is the same work (amended 2026-12-11). Preserve every other ambiguous match for review.
- Count a unique study as **attempted** when acquisition starts, even if access or parsing fails. Count it as **successfully analysed** when extraction completes and yields a validated content-level profile with supported evidence. Show the two counts, abstract-only analyses, and failures separately. Discovery hits and retries consume no additional study slots.

## Verification, budgets, and recovery

| Configurable study or workflow limit | Initial value |
| --- | --- |
| Initial unique studies | 25 |
| Studies screened on the decision-first path | 12 top-ranked (10–15) |
| Full-text documents on the decision-first path | CLI control targets 3 from 6. New dashboard jobs use the coverage profile below. |
| Luna calls on the decision-first path, after discovery | At most 18 (amended 2026-12-12 from 15) |
| Targeted verification calls for the decision | At most 6, never taken from the gap reserve |
| Luna calls reserved for literature gaps | 8 (2 for synthesis and support, up to 6 for limitation reads) |
| Candidate gaps | Up to 5 literature gaps; the decision itself names at most 3 candidates |
| Verification rounds shared across all candidates | 2 |
| Additional unique studies per round, across all candidates | Up to 10 |
| Total unique studies attempted per run | At most 45 |

Dashboard coverage profile (2026-12-13). New interactive jobs screen 15 of 25 studies and seek up to eight full texts from 15 eligible screened studies with up to three simultaneous transfers. This overrides the screening and acquisition defaults above only for those jobs. Existing jobs and controlled experiments retain their settings. New coverage-v2 dashboard jobs reserve 2,048 output tokens per five-study screening call in both screening phases instead of the standard 1,500. Total job limits and evidence standards stay unchanged. The decision model receives full-text availability and same-version evidence aliases. The literature stage uses at most its eight reserved calls. The UI separates the initial idea assessment from independently adjudicated literature candidates.

Also bound model calls, tokens, elapsed time, and retries. Engine 2 limits Luna to six dispatches per rolling minute using a 62-second safety window and persists timing before network I/O. Up to five dispatches may be in flight together within that window. Unresolved reservations remain charged on restart. Stop dispatch on payment or quota errors. Keep paid providers and fallback routes disabled for Engine 2. Track model identity, usage, missing telemetry, and duration. Report incomplete searches as coverage limits.

The critic can **retain** a supported scoped claim, **refine** and recheck a narrowed claim, **reject** a claim addressed by a decisive counterexample, or return **uncertain** when the evidence is insufficient. Stop searching a candidate early when evidence is sufficient or decisive. A refinement creates a new revision. A decision on the old wording cannot validate the new one.

Advance the session's corpus version when new evidence is committed. Update the graph and reassess existing candidates before publishing. Reassessment can reuse stored evidence. Final decisions must identify the corpus version examined; unresolved candidates remain uncertain when budgets run out.

Persist committed stage checkpoints in SQLite. Resume interrupted jobs from the last committed stage. Use stable keys, idempotent writes, and unique study-attempt records so replay can finish partial work across files, SQLite, and Chroma. Reserve shared budget before dispatch. An interrupted external call may already have incurred cost: record the unresolved attempt before any bounded retry.

## Privacy and evaluation

Treat research ideas, provider records, and paper text as untrusted input. The controller chooses permitted tool destinations and enforces budgets. Validate document download destinations and redirects and bound transfer size and duration. Keep credentials in backend configuration and render external text safely in the dashboard.

Hosted inference can transmit research ideas, queries, and selected paper passages to the configured model service. Make that data flow visible before use. Local embeddings run on-device. Academic searches transmit queries to the selected discovery providers even with local inference. Keep secrets and raw private inputs out of routine logs.

Evaluate basic LLM, standard RAG, fixed sequential workflow, and adaptive agentic workflow. For the primary fixed-versus-adaptive comparison, hold the model, available tools, starting corpus, frozen searchable pool, and resource ceilings constant. Record actual consumption and corpus/configuration versions. Use live discovery for operational demonstrations.

Create small controlled fixtures with known counterexamples early. Use a manually labelled sample to measure extraction correctness and completeness, including facts missed by initial retrieval. Team members assess retrieval relevance, citation support, counterevidence detection, decision correctness, and gap usefulness, independently where feasible. Report latency and token consumption alongside quality, including uncertain outcomes and reviewer limitations.

### Engine 2 integration boundary

Use `UnderstandingHandoff.papers` for per-version readiness, field states, and verified counts. Use `PreliminaryRun`, `EvidenceResult`, or the comprehensive `StrategyRun` for observations and citations. Preserve exact scope and distinguish source coverage from retrieval and verification outcomes.

`Verified` means model-verified. The earlier small audit found two false accepts in seven outputs. The latest targeted recheck blocked both, with all five previously confirmed statements passing the final validator after replaying the saved responses. Fresh-paper production acceptance remains open. [Engine 2 specification](specs/002-research-understanding/spec.md) · [Saved clause evaluation](evaluation/results/engine2-clause-support-recheck.json)

# Adaptive Document Processing Implementation Plan

**Status** Approved, implemented and evaluated incrementally. Acceptance is measured in [verification.md](verification.md).

## Affected modules

| Area | Planned change |
| --- | --- |
| `src/research_gap/contracts.py` and `acquisition/contracts.py` | Introduce canonical source, representation, page, region, text artifact, and coverage records. Preserve legacy `SourceDocument`, `Passage`, and `Extraction` reads. Introduce an explicit provenance reference for new passages and a representation-aware corpus membership contract. |
| `acquisition/parser.py`, parser adapters, and `acquisition/service.py` | Separate PyMuPDF observation from layout decisions and evidence acceptance. Manage bounded parser batches, failed units, and conditional fallback. Keep legally permitted acquisition separate from parsing. Add a PyMuPDF4LLM adapter only for the installed offline capability. |
| `acquisition/repository.py` and shared SQLite initialization | Add immutable representation storage, page and region checkpoints, parser attempt reservations, and corpus membership. Keep source and study deduplication. Coordinate shared schema work through one integration change. |
| `rag/chunker.py`, `rag/store.py`, and `rag/retrieval.py` | Consume eligible artifacts and verified continuity boundaries. Preserve model revision, token policy, and vector configuration. Use versioned index membership and hydrate evidence from SQLite. Bound neighbor expansion to eligible adjacent spans. |
| `understanding/evidence.py`, `understanding/engine.py`, and profile contracts and repository | Resolve citations against the selected representation and carry extraction and indexing coverage into field diagnostics. Bind saved fields and profiles to an analysis revision. Keep the existing mock analysis and independent claim-support check. |
| `understanding/workflow.py`, worker and applicable API projections | Wire the new contracts through one integration change. Expose availability, parse coverage, retrieval coverage, and analysis status for the same session and job. Preserve existing fixture and discovery entry points and response semantics for historical jobs. |
| `retrieval_evaluation.py`, `evaluation/`, and relevant tests | Score original-PDF evidence anchors across extraction revisions. Keep the existing frozen pilot, add an unseen set, and verify restart, version isolation, and citation invariants through normal entry points. |

## Migration and compatibility

1. **Add versioned storage.** Add tables or explicit versioned records for representation manifests, physical pages, validated regions and text artifacts, parser attempts, corpus membership, and new citation references. Use an idempotent schema version step. Use scoped foreign keys and uniqueness checks for session, job, source, artifact, page, and attempt identities where applicable. Check a fresh database and a copy with completed discovery, acquisition, RAG, and analysis artifacts.
2. **Retain historical citation resolution.** Leave existing source, passage, corpus, and profile IDs and committed payloads readable. A compatibility reader resolves a legacy page citation against the original saved page string and the original offsets. Existing versioned assets and geometry can be linked as provenance when available. Preserve missing legacy coordinates as unknown. Skip data rewrites during rollout.
3. **Reuse verified source assets.** Reprocess previously acquired PDFs from local storage when their stored hash and scope match. A missing asset or checksum mismatch is an explicit source failure. Use the existing acquisition policy for any later fetch. Link a new representation to the verified source without changing the selected paper version or charging another study slot for the same job.
4. **Build side-by-side index and analysis revisions.** Include the representation and schema in the new passage and index membership identities. Use the same BGE model settings and ChromaDB cosine configuration with a separate index generation. A new corpus snapshot points at the accepted representations. Reuse committed analysis only on the pinned corpus and configuration. An intentional reassessment creates a new analysis revision and uses the applicable remaining or separately authorized budget.
5. **Publish and recover safely.** Journal parser work in SQLite before dispatch. Bound and hash local writes and make them durable before referencing them. Make readiness visible only after the required rows and accepted vectors are committed. An interrupted or abandoned new generation leaves historical citations and corpus membership intact. Verify rebuild and restart by comparing committed IDs, text hashes, counters, and eligible retrieval results.

## Failure handling and acceptance checks

| Failure | Expected outcome |
| --- | --- |
| Encrypted or unreadable source, missing local asset, or hash mismatch | Preserve the access and source outcome. Keep exact-version abstract coverage where available. Emit no PDF region as accepted evidence. |
| Timeout, subprocess crash, or deadline midway through a document | Record the unresolved attempt and failed or pending units. Reuse committed sibling units on resumption. Spend only a new bounded reservation on an allowed retry. Keep page numbering and the current corpus stable through interruption. |
| Ambiguous gutter, mixed author and abstract block, or figure labels beside body text | Retain independent validated regions. Escalate only blocks or pages whose order matters and remains unresolved. Preserve gap boundaries. |
| Corrupt glyphs inside a formula, table, or prose sentence | Quarantine the smallest region that can be separated without changing meaning. Prevent citation or chunk continuity across the unresolved area. Never count a stripped or guessed operator, qualifier, or unit as recovered evidence. |
| Fallback unavailable, disagreements between parsers, invalid coordinates, or unsupported output | Record the candidate outcome and retain previously accepted evidence. Withhold the affected region unless it passes source alignment and coverage checks. Continue with other eligible work. |
| Duplicate text from overlapping regions or chunks | Bind duplicate source spans to one evidence identity for evaluation and preserve one study count. Keep original passage rank positions when measuring retrieval. |
| Partial vector write, interrupted manifest commit, or ChromaDB index loss | Do not serve unready evidence. Reconcile or rebuild from committed canonical artifacts. Verify the old and new corpus views remain separately resolvable. |
| Retrieval misses, incomplete extraction, or incomplete indexing | Record the respective reason. Engine 2 preserves `insufficient_evidence` unless a supported claim resolves or an explicitly scoped complete review justifies `unreported`. |

## Incremental implementation sequence

| Increment | Work and gate |
| --- | --- |
| **1. Add contracts and provenance fixtures** | Land schema and compatibility readers first. Use controlled single-column, two-column, abstract-only, and partially damaged fixtures. Gate on legacy citation resolution, coordinate transforms, source-version isolation, and idempotent migration on fresh and populated databases. |
| **2. Isolate faulting pages** | Retain the existing checks per physical page. Journal passing and failing pages independently and expose partial coverage. Gate on replay after interruption, retained physical page numbers, exact text and source mapping, and recovery of eligible evidence from the frozen pilot. |
| **3. Validate layout and recover independent regions** | Replace the global midpoint rule with line- and region-based validation. Isolate formulas and figures with known faults, then test the installed PyMuPDF4LLM with OCR off on unresolved layouts. Gate on correct order on annotated pages, preservation of clean prose, a bounded fallback policy, and quarantine of unmappable or corrupt content. |
| **4. Connect RAG and research understanding** | Index only accepted regions using the existing embedding and token policy. Resolve citations by representation, and propagate coverage and unknown reasons through the existing worker with deterministic model responses. Gate on no cross-gap chunks, no cross-version retrieval, no duplicate study counts or budget charges, and no `unreported` status caused by a missing page. |
| **5. Compare and review** | Run baseline and candidate on the same frozen five-paper pilot. Freeze the candidate policy before running the unseen set. Review recovered and rejected evidence, missed queries, index rebuild, and parser latency. Present the results for approval before enabling another fallback class or integrating a live LLM. |

## Evaluation design

### Frozen before-and-after comparison

Use the same five versioned PDFs and 30 queries in [early-exit-retrieval-v1](../../../evaluation/datasets/early-exit-retrieval-v1.json). Keep the fixed paper scopes, BGE revision, token settings, ChromaDB cosine configuration, query ranks, and duplicate-evidence scoring. Run the existing system and each approved increment against independent copies of the frozen inputs. Preserve the published baseline of 4/30 Recall@5, 6/30 Recall@10, and 0.0747 MRR@10, with four PDF rejections. [Pilot scores and timings](../../../evaluation/results/early-exit-retrieval-v1.json)

The four rejected PDFs currently have reviewed page locations but no canonical-text offsets for their gold evidence. Before inspecting candidate output, freeze the full expected evidence spans against the original rendered pages, with PDF hashes, physical page numbers, and reviewed source coordinates or transcript as needed. If scoring requires a revised ground-truth representation, score both baseline and candidate under the same revised matching rule and retain the originally published baseline separately. Count repeated passage matches to one gold span once, using the first matching raw rank.

For every query, report whether the expected evidence was visually present, recovered by parsing, indexed, and retrieved. Report page and region coverage, reading-order accuracy, invalid-character and source-mapping errors, false evidence acceptance, gold spans lost at region boundaries, Recall@5, Recall@10, MRR@10, and residual misses. Keep absent or failed evidence in the full denominator and show the indexable subset separately. Report primary and fallback invocation counts, parse and recovery time, indexing time, and median and p95 retrieval latency on the same host and CPU settings. Record failures and budget exhaustion with reasons.

Hard gates are 100% citation resolution integrity, zero chunks crossing quarantined regions, zero duplicate active canonical regions, and legacy citation and restart checks passing. The unseen-set targets are at least 90% evidence availability and 85% end-to-end Recall@10. Measure those separately from conditional retrieval on available evidence. Treat the 17 anchors observed on passing pilot pages as candidates for reviewed recovery. Lock the extraction policy before opening or scoring the unseen PDF set. Report hard-gate violations and unmet targets without relaxing acceptance rules.

### Proposed unseen paper set

Freeze **12 English, legally accessible papers**, six queries per paper for **72 labeled queries**. Select two distinct studies in each layout group below, using different templates or hosts within a group where feasible. Use Engine 1 and the existing approved discovery providers. Keep PDFs and versions from the frozen pilot and parser-development fixtures out of this set.

| Two papers per group | Proposed sampling frame and challenge |
| --- | --- |
| Clean native one-column | Recent open statistics or optimization preprints with ordinary prose. Tests for regressions in the fast path. |
| Native two-column | Open conference papers on a different topic, such as databases or distributed systems, with figures and captions beside prose. Tests gutter and ordering inference. |
| Mixed-width layout | Open articles with a centered author block, an abstract beside body text, or full-width sections and captions across columns. Tests layout transitions. |
| Dense equations | Open applied-math or signal-processing papers with inline and display math, subscripts, and nearby explanations. Tests separability and symbol fidelity. |
| Tables and figures | Open empirical papers with multilevel table headers, units, or figure labels carrying sampled evidence. Tests provenance within structured regions. |
| Weak text layer | Legally accessible archived papers with image-only or partially misencoded pages, located through approved sources. Tests correct abstention and partial recovery with the approved adapters. |

Freeze the discovery query and selection rule in advance. Use rank order within strata, verify eligibility and layout from the rendered PDF, and retain a selection log. Keep any unfilled stratum explicit if sourcing fails. Give a reviewer who has not tuned the parser the files and query prompts, and use independent review of disputed labels where available. Lock the PDF hashes, original-page anchors, expected blank or unavailable cases, labels, and pass criteria before the candidate sees the set. Run the baseline and locked candidate once for the approval comparison. Use failures for later diagnosis with a fresh holdout for the next tuned policy.

Keep corrupted synthetic fixtures and induced crashes in the regression suite alongside the real-paper holdout. Run the standard PowerShell `unittest` suite, the normal acquisition and Engine 2 worker acceptance checks, and the frozen retrieval runner. Record exact commands, baseline and candidate revisions, model and index configuration, dataset checksums, reviewer limitations, and any unverified acceptance criteria in [verification.md](verification.md).

# Adaptive Document Processing Architecture Amendment

**Status** Approved for incremental implementation. This amendment to [ARCHITECTURE.md](../../../ARCHITECTURE.md) and its [implementation plan](adaptive-processing-plan.md) cover document processing, citation storage, indexing, and research understanding.

## Decision

Introduce a parser-independent document representation between acquisition and retrieval. Keep PyMuPDF as the fast primary parser. Validate and commit evidence at physical-page and region level. A document can produce usable evidence when other pages or regions fail. Pages are never renumbered, and a passage cannot join text across an unresolved region or an unverified reading-order boundary.

The frozen pilot found four complete parse rejections caused initially by one midpoint assumption. With the current checks applied independently, 70 of the 101 pages in those four PDFs passed and 17 of their 24 reviewed anchors were present on passing pages. Three pages in one PDF also contained damaged equation characters. The design must distinguish usable prose, uncertain reading order, and corrupted text so each receives the appropriate treatment. [Frozen retrieval pilot](../../platform/evaluation/verification.md) · [Current page parser](../../../src/research_gap/acquisition/parser.py)

## Canonical contracts

The following names describe proposed records. PDF, page, region, and index identities are separate so a new parser run cannot rewrite an existing citation.

| Record | Required identity, provenance, and behavior |
| --- | --- |
| **Source document** | Stable session-scoped source ID, study ID, acquired paper-version ID, exact PDF SHA-256 and local asset reference, access outcome, and acquisition provenance. Persist available abstracts as separately sourced text for that same version. A changed PDF hash creates a distinct source asset even when the provider version ID stays the same. |
| **Representation revision** | Immutable manifest tied to one source asset, representation schema version, validation and fallback policy revision, planned page inventory, selected page and region records, and coverage summary. Identify the selected parser, version, configuration, and any required model-assets fingerprint per accepted region. Preserve the representation ID in every downstream artifact that uses its text. |
| **Page record** | Original one-based PDF page, dimensions, CropBox, rotation, and transform to a common coordinate space. Record page outcome (`complete`, `partial`, `verified_blank`, `unavailable`), reason codes, region membership, and known ordering relations. Record a missing or unprocessed page explicitly even when extraction never reaches it. If the page inventory itself is unavailable, record that separately. |
| **Region record** | Page ID, geometry, role, candidate origin, validation outcome (`accepted`, `quarantined`, or `unavailable`), reason codes, and accepted text artifact ID where applicable. Separate safely ordered prose and captions from figures, tables, formulas, metadata, and unresolved text. A region may contain multiple blocks when their continuity has been established. Preserve parent associations where known, such as a caption linked to a figure. |
| **Text artifact and source map** | Immutable UTF-8 text with a content hash. Cite start-inclusive, end-exclusive Unicode character offsets into this artifact. Map text spans to physical pages and their source boxes or polygons, retaining multiple fragments for multiline evidence. Boundaries carry explicit continuity status. Only accepted text has an indexable artifact. Optional candidate diagnostics stay outside evidence retrieval. |
| **Passage and coverage reference** | Every new passage binds its ID to the representation revision, immutable text artifact, exact offsets, and chunk configuration. Retrieval returns its paper version, physical page or abstract location, and source coordinates. The corpus snapshot binds the representations examined. Coverage separately records access, parsing, indexing, and what analysis reviewed. |

Normalize geometry to points relative to the **top-left of the unrotated PDF CropBox**. Save the transform from each adapter's coordinate space and use the inverse transform when rendering a citation. Offsets describe the stored text artifact. Coordinates describe the PDF. Require the quoted text to equal the stored slice and the slice to map to the right source fragments. Log permitted normalization rules and their revision. An unverified character or synthetic content cannot support a factual citation.

## Adaptive parsing and region recovery

1. **Inspect the source.** Validate the admitted file and expected page inventory in an isolated parser process. Preserve acquisition and access outcomes independently. Encrypted or unreadable sources stop at the source boundary and retain independently available abstracts.
2. **Run native extraction first.** PyMuPDF emits blocks, lines, spans, positions, and text for each physical page. Process bounded batches for speed. Apply checks for invalid glyphs, missing text, clipping, geometry, and uncertain direction or reading order to the smallest verifiable region.
3. **Validate layout from local geometry.** Infer columns and gutters from recurring line bands within the page or section. Use line and baseline relationships, with tolerance tied to typography, to separate block union artifacts from actual overlap. Classify or isolate headers, equations, figures, and their captions before inferring prose order. Handle full-width regions as boundaries where surrounding geometry supports that role. Record only confident order relations. If two regions have uncertain relative order, keep their text separate.
4. **Recover around gaps.** Accept independently verified prose adjacent to a corrupted formula or unresolved figure. Hold a sentence together if removing a damaged fragment would change its meaning. Index captions independently when their wording is intact. Defer table-cell or equation claims until the relevant row, column, symbol, or qualifier can be aligned to the PDF.
5. **Request a bounded fallback only where needed.** Evaluate PyMuPDF4LLM on unresolved layout regions using its installed local package with OCR disabled. Its layout boxes can propose classification and ordering. Reuse already validated native text when alignment permits. Check candidate text and geometry through the same acceptance rules. Keep clean native regions when a fallback offers lower coverage or introduces substitutions. Deduplicate candidate regions that map to the same original source span.
6. **Publish accepted evidence and explicit coverage.** A failed page or candidate leaves a recorded gap. Publish accepted independent regions even when a sibling fails. Keep aspect-specific coverage for excluded or unresolved formulas, tables, or continuity where that affects understanding. A visually verified blank page is covered without producing passages.

| Fallback contract | Proposed boundary |
| --- | --- |
| **Request** | Approved source ID and private asset handle, requested physical pages or region boxes, reason for escalation, and remaining wall-time, page, attempt, and output limits. An adapter that requires a wider input may propose wider coverage within the approved limits. |
| **Result** | Parser and configuration fingerprint, candidate regions and their source maps, declared coordinate space, coverage entry for every requested unit, diagnostics, and measured usage. Timeouts and partial results use the same contract. |
| **Selection policy** | A deterministic controller checks installed capabilities, the fault type, remaining limits, and retry history before dispatch. Prefer a native retry for a transient failure. Route ambiguous order to a layout adapter and route missing or corrupt text to a recognition adapter only when that adapter is approved. Settle the attempt with an explicit outcome even when there is no accepted text. |

Docling and OCR can join through this interface after separate approval. OCR candidates must meet the same source-grounding and semantic checks, with their recognition method recorded. Adapter-specific output stays inside document processing. RAG and Engine 2 consume accepted text and coverage records through the same ports. Keep `BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, the 400-token chunk limit, up to 50-token overlap, and the current ChromaDB cosine configuration.

## Research understanding and evidence coverage

- Preserve the existing field statuses. `supported` and `explicit_negative` still require a resolved citation and separate claim-support verification. A partial document can support a fact or an explicit negative when the accepted evidence is sufficient.
- An incomplete text layer, quarantined relevant region, failed index, retrieval miss, or exhausted review budget yields `insufficient_evidence` when no supported fact was found. Store structured reasons for those cases so they remain distinguishable. A missing field stays unknown even when all text currently available to the model has been reviewed.
- Allow `unreported` only for an explicit review scope with known extraction and indexing coverage and completed review of that scope. Report abstract-only review as such. A full-paper result requires the required pages and regions to be accounted for, with gaps that could affect the field resolved. Until field-level coverage can be established reliably, any unresolved content gap prevents a full-paper `unreported` result.
- Keep acquisition attempts and successful analyses counted by distinct study. A recovery attempt, replacement representation, repeated passage, or retry consumes no additional study slot in the same job. Surface partial full-text analysis and abstract-only analysis separately.

## Persistence and recovery

SQLite owns source membership, parser attempts, manifests, coverage, corpus membership, and citation references. Local storage owns PDF bytes and immutable text artifacts. ChromaDB remains a rebuildable index. A worker reserves each bounded parser attempt before dispatch and records an unresolved result after interruption. Commit validated page or region work independently so resume can reuse verified siblings. A complete manifest also accounts for unprocessed pages when a time limit ends the run.

Persist and hash files before making their records referenceable. Build the new vector generation against a pinned representation and expose it through the current readiness checks only after its accepted passages are durable. Keep the previous corpus and citations addressable during failure or replay. Publishing new evidence creates a new corpus snapshot. Keep already committed profiles on the representation and corpus they examined. An explicit reassessment uses a new analysis revision and the applicable budget.

## Approval scope

The proposed order is additive contracts, page isolation with the current guards, block-level layout recovery with the installed tools, and a frozen comparison. The [implementation plan](adaptive-processing-plan.md) specifies migration, failure cases, and approval gates. Dependency additions, external or OCR providers, and live LLM integration require separate approval.

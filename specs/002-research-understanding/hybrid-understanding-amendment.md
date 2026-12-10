# Hybrid research understanding

Status — Approved for offline implementation · 2026-12-10

Engine 2 would use comprehensive analysis to establish what the validated paper text says and targeted retrieval to answer questions left open by that analysis. The approved document-processing policy and the locked BGE Small/SQLite FTS5/ChromaDB retrieval policy remain the source and retrieval baselines. MiniLM remains disabled by default. This amendment concerns extraction and evidence verification. [Approved architecture](../../ARCHITECTURE.md) · [Retrieval policy lock](../../evaluation/datasets/hybrid-retrieval-policy-v1-lock.json)

## Two evidence paths

```mermaid
flowchart LR
    S["Validated paper version"] --> B["Token-budgeted document batches"]
    S --> R["Locked paper-scoped hybrid RAG"]
    B --> V["Resolve citations and check support"]
    R --> V
    V --> M["Merge and deduplicate checked claims"]
    M -->|"Unresolved field, weak support, or possible contradiction"| R
    M --> P["Publish claims, field outcomes, and coverage"]
```

**Comprehensive analysis.** Plan ordered batches from the accepted canonical regions of the exact acquired version. The parser's region order and quarantine boundaries control what enters the batches. Prefer paragraph and region boundaries. Subdivide long accepted regions into exact slices with stable IDs and source-relative offsets. A batch may contain several separately identified slices, with a visible boundary between them. No slice joins across missing text or a quarantined region. Use limited boundary context where a sentence or qualification continues and count overlapping text once in coverage. Missing PDF evidence remains visible. If only an abstract is usable, label the examination abstract-only. A metadata-only record consumes no extraction calls.

**Targeted retrieval.** Use the locked retriever on the same paper version for an unresolved field, an unsupported or underspecified proposal, or a possible contradiction. Build the search from the field or a checked claim and its context. The controller selects searches and stops when a limit is reached, no new usable evidence is found, or the issue has been resolved. Verification queries seek both supporting and disconfirming evidence. Save the searches, candidate IDs, and evidence examined. Cross-paper contradiction checks remain the responsibility of the later comparison and verification engines.

Each comprehensive request asks for all six fields — problem, methods, datasets, metrics, findings, and limitations. An empty list means that the batch yielded no proposal for that field. It carries no paper-level conclusion. Validate the complete response schema locally. Decode errors, truncation, and incomplete responses leave the batch unresolved unless a separately checkpointed retry or split succeeds.

The comprehensive path may see validated references and related work as source context. A reference must support attribution to the cited prior work. Its presence alone cannot support a claim about the current study's methods or results.

## Contracts and claim handling

| Record | Proposed contents |
| --- | --- |
| Batch manifest | Session, job, corpus, study, version, document, representation, ordered slices, stable batch ID, policy and prompt revisions, planned and actual token counts, checkpoint state. |
| Slice or citation | Allowlisted slice or passage ID, region or abstract location, exact start/end offsets, text digest, and source-line coordinates where available. |
| Claim proposal | Field, atomic statement, polarity, qualifiers, candidate citation references, and proposal origin. Qualifiers include population, dataset/split, metric/unit, comparator, conditions, and values where applicable. |
| Verified claim | Stable identity and links to all proposal origins, resolved citations, support verdict, and related or contradictory claims. |
| Profile and coverage | Validated claim inventory, existing six-field projection, source availability, parse gaps, planned and successfully reviewed spans, unreviewed areas and reasons, and budget usage. |

1. Resolve every proposed citation against its request allowlist and the stored session, job, corpus, study, version, document, representation, and page or abstract offsets. A batch slice resolves to the same immutable source representation as a RAG passage. Server code creates the final citation. Model-provided coordinates or quotes can serve as proposals and must match the exact source.
2. Check semantic support independently of citation resolution. Evaluate the statement, polarity, and qualifiers against the resolved evidence. Use a shared support-checking interface across all strategies. Keep supported, contradicted, insufficient, and unavailable verdicts distinct. A verifier outage or ambiguous citation leaves the claim unpublished as a fact.
3. Merge exact or safely normalized duplicates within one paper version. Include qualifiers, units, and polarity in the comparison. Combine unique citation references and retain each contributing batch or retrieval checkpoint. Similar wording can flag a review pair. Distinct values, comparators, populations, or scopes remain separate until equivalence is established.
4. Preserve conflicting claims, their conditions, and the source spans supporting each. Compare claims with matching scopes before assigning contradiction. Do not settle a conflict by vote count or replace the evidence with a new uncited synthesis. Project only checked claims into downstream profiles. Existing consumers can keep the current six-field projection while a versioned claim inventory carries multiple findings and conflicts.

Keep **source availability**, **parser coverage**, and **LLM examination coverage** independent. A complete parser manifest can still have unreviewed batches, and a partial document can still support a specific claim. Track coverage as unique accepted source spans successfully examined, with failed batches and missing regions separately. Mark `unreported` only when examination covers the relevant validated content and unresolved gaps or failed calls cannot reasonably affect the field. Otherwise use `insufficient_evidence`. An author-supported explicit negative is a claim and requires its own evidence. Study counts remain study-level regardless of batch count, duplicates, or acquired versions.

## Budgets and recovery

Count the rendered request using the selected model's tokenizer or a verified conservative upper bound. Include instructions, schema, delimiters, citation IDs, and overlapping context. Reserve output space before packing input, including reasoning tokens if they count against the completion budget. If the route cannot expose a trustworthy context limit or input bound, leave hosted document batching disabled for that route. Never silently truncate source or model output. Bound calls, retries, input tokens, output tokens, wall time and estimated spend per paper and per job, under the existing worker limits. Batch extraction, follow-up retrieval analysis, and verification share this ledger.

Before dispatch, persist the ordered source slices, request/configuration digest, model identity, and reservation. Commit validated replies, coverage progress, and the next checkpoint transactionally. A replay reads completed work. An interrupted request with unknown billing stays charged against the reservation until reconciled, and any bounded retry receives a new reservation. Enforce the existing one-worker limit and preserve old per-field checkpoints. Changing strategy, prompt, model route, or budget policy creates a new analysis configuration.

## Provider boundary

Keep `ExtractionModel.propose` and `ClaimSupport` usable by the existing retrieval-first path and fixtures. Add a batch-capable provider-independent method and a structured reply envelope for split input/output usage, requested and served model, finish state, and latency. Keep transport and provider-specific validation outside the scheduler and claim merger. The model receives the selected public source slices and the instructions for the current operation. It has no authority to choose tools, scopes, or provider routes.

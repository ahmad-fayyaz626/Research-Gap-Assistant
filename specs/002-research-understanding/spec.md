# SPEC-002 — Engine 2: Research Understanding

- **Status:** Proposed for team review
- **Roadmap:** Milestone 5, after Milestone 4 provides document processing and evidence retrieval

## Start here

Engine 1 **finds studies**. Document processing **turns a permitted source into searchable passages**. Engine 2 **reads those passages and builds a paper profile**. Engine 3 uses the profiles to compare studies.

| File | Use it to |
| --- | --- |
| [plan.md](plan.md) | Understand the full flow, contracts, and module boundaries. |
| [tasks.md](tasks.md) | Assign work and merge changes in dependency order. |
| [verification.md](verification.md) | Run the acceptance checks and record results. |

## Input and output

The input is one session-scoped study with the exact indexed document version or a recorded source limitation. The output is a paper profile covering the research problem, methods, datasets, metrics, findings, and limitations. Each factual value links to the passage that supports it. The output also tells the next engine which source was examined, which fields remain unknown, and why any analysis was incomplete.

| Requirement | Observable behavior |
| --- | --- |
| RU-01 · Source identity | Keep the session, study, paper version, and document identity throughout analysis. Fail safely on a mismatched reference. |
| RU-02 · Paper-scoped retrieval | Look for evidence for each field within the chosen paper version. If the first retrieval is insufficient, try a bounded wider retrieval or inspect relevant sections from the same source. |
| RU-03 · Grounded extraction | Accept an extracted fact or explicit negative only if the citation resolves to the exact source span and that span supports the statement. Give downstream callers a reason for a rejected claim. |
| RU-04 · Unknowns | Distinguish `unreported` in the material examined from `insufficient_evidence`. Preserve what was examined. An abstract supports only what it explicitly states. Metadata-only input cannot produce content facts. |
| RU-05 · Durable handoff | Save one validated profile per analysis of a study/version and its coverage outcome. Resuming uses committed results and does not duplicate fields, profiles, or counter increments. |
| RU-06 · Run coverage | Count a study as successfully analyzed once per run after a validated profile with content-level evidence is committed. Record abstract-only analyses and failures separately. Acquisition owns attempted-study counts. |
| RU-07 · Bounded execution | Record model calls, tokens, estimated cost when available, and elapsed time. Enforce shared limits and report budget, retrieval, or model failures as partial coverage or failure. Other studies can still finish. |

Acquisition and parsing belong to [document processing](document-processing/README.md). Chunking, embedding, and index writes belong to [RAG](rag/README.md). Both are Milestone 4 prerequisites grouped under the Engine 2 folder for planning. Engine 2 analysis itself is Milestone 5. Cross-paper comparison, the graph, gap proposals, and gap decisions belong to later engines. See the [approved architecture](../../ARCHITECTURE.md) and [roadmap](../../ROADMAP.md).

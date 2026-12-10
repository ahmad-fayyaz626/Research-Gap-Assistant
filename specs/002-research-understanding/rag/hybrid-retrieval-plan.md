# Hybrid evidence retrieval proposal

Status: Approved and implemented for diagnostic evaluation

Keep the current document parser, canonical artifacts, token-aware chunking, pinned BGE Small weights and Chroma collection. Extend the paper-scoped retrieval path in stages. Score each stage on the inspected datasets, then freeze one configuration before testing it on fresh papers.

## 1. Separate query encoding from passage encoding

Add a query method to the embedding adapter. Test the pinned model with and without its recommended BGE query prefix, then select the setting using the diagnostic comparison. Count the prefix and special tokens against the model limit. Keep passage vectors and their identities reusable.

In research understanding, generate up to three deterministic queries for each of the six existing fields. Start with the field template and add variants using validated public metadata and concrete field vocabulary. For example, a datasets query can ask for named sources, population, collection period, or benchmark splits. Compare a title-only expansion against a variant with a small set of terms drawn from that paper’s title and verified abstract. Prefer terms tied to the field over repeating the entire title across all six fields. Labels, answer terms from reviewers, and text from another paper are excluded from query construction. Record the template revision and variant ranks.

## 2. Add a scoped lexical index

Add an SQLite FTS5 index over committed passage text. Use SQLite’s BM25 ordering and a stable passage ID tie-break. Bind tokenized match expressions as parameters and cap the number of terms. Check scientific names, metric acronyms, hyphenated words, and units in tokenizer tests. Use the current English analyzer as the initial comparison.

Map lexical rows to the exact committed passage generation. Before ordering or applying the candidate limit, restrict candidates by session, job, ready corpus membership, study, document, version, and exclusions. Hydrate returned IDs through authoritative passage storage. The implementation uses a derived FTS5 table per scoped paper generation so other papers cannot change BM25 statistics. Confident bibliography entries are excluded from both ordinary channels and retain their original text and citations.

Use an additive migration and a replay-safe rebuild from committed passages. Publish lexical readiness only after all rows for the generation are available. On interrupted builds, reuse completed dense artifacts and retry lexical work within an explicit budget. When FTS5 is unavailable or a derivative is stale, retain a bounded dense fallback and record the reason. Verify fresh and existing SQLite schemas, stale-row exclusion after a document-version change, and replay after interruption.

## 3. Test section metadata and fusion separately

Attach an optional section label to candidate metadata when a validated heading and reading order establish the relationship. This metadata is a search hint. Passages under ambiguous headings, elsewhere on the page, or across a quarantine boundary can retain an unknown section. Keep the full dense and lexical candidate pools. Test a small section-preferred branch and retain it only if it improves results without suppressing evidence outside typical sections.

Compare BM25 alone with reciprocal rank fusion, beginning with the diagnostic constant of 60. Use up to 100 candidates per channel and up to three query variants per field. This bounds the dense and lexical union at 600 passage IDs before deduplication and at the actual passage count. The optional section branch can contribute up to 100 candidates for ablation. Enforce one contribution per channel for a passage and use a stable ID to break ties. Collapse duplicate source spans within the same representation, page, and region before taking final ranks, while preserving disjoint evidence. Use a configurable four-second field deadline to control stage dispatch and SQLite progress. Native BGE and Chroma calls already in progress may finish past the deadline.

Return the existing immutable citations after resolving each accepted candidate. Record branch ranks, exclusions, errors, and timeouts. The understanding module continues to distinguish extraction gaps, evidence with no retrieved hit, and claims lacking support. Search metadata and ranking scores do not enter the cited quote or attest to claim support.

## 4. Gate optional cross-encoder reranking on candidate recall

Measure the top-20 and full-union evidence coverage against the 95% candidate target, with separate denominators for all applicable labels and labeled evidence that was indexed. These counts bound any reranker restricted to those candidates. The approved MiniLM experiment has its own explicit analyst factory and never changes the frozen baseline. The bounded `review` interface can later serve validated text to a direct reviewer using a passage cursor, token and passage limits, a deadline, and explicit incomplete-source status. The default worker calls ordinary retrieval and bounded rank expansion.

## Evaluation and release criteria

Use the five-paper pilot and the inspected 12-paper set for diagnostic ablations. Compare the current dense baseline, query instruction only, field templates only, lexical only, section preference only, dense plus section preference, dense plus lexical fusion, fusion plus sections, and optional reranking over identical candidate lists. Fix candidate budgets across comparisons where possible. Report counts by field and paper, first exact evidence rank, end-to-end and evidence-conditional Recall@5/10/20/50, MRR@10, unique candidate-pool recall, query-time median and 95th percentile, CPU and memory usage, and added indexing costs. Record any case in which a branch lowers the baseline rank. A failed branch should be visible in the results.

Reserve a fresh evaluation set before tuning production templates or weights. Aim for 18 disjoint Engine 1 studies and up to 108 field queries, with balanced topic and layout coverage and cases involving sparse or atypical evidence. Check study aliases and preprint/publication versions against both inspected sets. Freeze eligibility rules, paper IDs and hashes before viewing the benchmark, and have a reviewer independently record applicable queries and source spans, including equivalent alternative spans where they answer the same question. Lock a separate blind review procedure for unjudged high-ranked passages and report enrolled labels and adjudicated results separately. Score field-level production queries as well as specific questions generated by the reviewers. Keep labels away from implementation and configuration selection. If an unseen result informs a change, that set becomes diagnostic and a new validation set is required.

Carry forward the accepted gates of at least 90% evidence availability and 85% end-to-end Recall@10, with 100% citation resolution, zero chunks crossing quarantined regions, and zero duplicate canonical regions. Report extraction availability separately from retrieval misses. Approve latency and resource ceilings before the final lock. Reuse the normal Engine 2 entry point for acceptance checks, alongside offline regression tests for migrations, version and session isolation, replay, fallback, and deduplication.

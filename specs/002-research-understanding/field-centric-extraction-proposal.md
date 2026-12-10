# Field-centric extraction proposal

Status — Proposed for approval, 2026-12-10. This audit used the two existing diagnostic papers and saved runs. Individual verification is the default. Batched verification remains experimental.

## Claim audit

The four comprehensive runs retained 127 records with valid citation references and no semantic verdict. They include the same papers under two strategies. Methods and findings account for 105 of the 127. The reading prompt asks each batch to populate six lists without defining when a separate item is warranted. The merge key includes the field and exact subject, attribute, value, polarity and qualifiers after whitespace normalization. Alternate wording, a different field, or a more specific restatement survives that merge. The individual path also verifies during extraction, before it can see later sections.

| Diagnostic arm | Fold overlap | Attach detail | Retain distinct | Review scope or evidence | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Adam B | 6 | 12 | 19 | 7 | 44 |
| Adam C | 8 | 8 | 10 | 7 | 33 |
| Pruning B | 6 | 6 | 12 | 3 | 27 |
| Pruning C | 3 | 9 | 8 | 3 | 23 |
| **Total** | **23** | **35** | **49** | **20** | **127** |

One reviewer assigned a primary disposition to each record using its text, field, cited spans and related claims in the same arm. Fold overlapping records into existing entries and retain any added citations. Attach details to the method, result or protocol they qualify, with their own citations where needed. Retain independently meaningful results and values. Route ambiguous, overbroad or incomplete assertions to focused review. These labels describe proposed handling of generated claims. They supply neither support verdicts nor a paper-wide completeness estimate. [Claim-level review](../../evaluation/results/engine2-field-claim-audit.json)

- *Adam* repeatedly described first-order gradients, stochastic objectives and adaptive moment estimates. Group these under the problem and algorithm entries. Preserve bias correction, named defaults and their tested scope, and the conditional step bounds. The online convex setting belongs with the regret result. The regret definition belongs in metrics and can be linked to that result. Suitability for large datasets does not establish which datasets the study used.
- *Pruning Early Exit Networks* restated its two pruning procedures and fine-tuning settings. The 20 rounds, 10% pruning per round, and 10 fine-tuning epochs belong with the protocol and source spans. Preserve the separate operating points of up to about 20% compute reduction without performance loss and roughly half the compute at about 4% lower best accuracy versus the unpruned baseline. Keep the original scope and reported units. Keep the authors’ inference about separating pruning and early exit qualified by the high-accuracy setting. Keep the proposed cause of last-exit performance attributed and tentative.

## Proposed execution

1. **Read.** Build a version-scoped manifest covering all validated canonical regions before dispatch. Each successful section-aligned request emits concise cited notes into six field lists. Empty lists apply to that request only. Map short request-local evidence IDs to stable exact offsets. On restart reuse the manifest and settled replies. Report accepted, successfully read, unread and quarantined source separately. Allow one bounded split on output length or recoverable schema failure. A failed batch remains unread.
2. **Consolidate.** Resolve citation IDs and group observations across sections in Python. Merge exact matches and explicit aliases within the same study, version and reporting scope. Preserve polarity, author attribution, population, experiment, comparator, metric, numeric value, original unit, direction and conditions. Link a fact across fields without creating two verification requests. Keep independent values, conflicts and ambiguous equivalences separate. Use Python alone for the first pilot’s consolidation.
3. **Investigate actionable gaps.** After reading completes or reaches its reserved bound, use locked paper/version-scoped RAG for a missing key field, a specific weak citation or a contradiction. Consolidate new notes before verification. Report gaps caused by parsing or reading limits as insufficient evidence. Use unreported only when examination of the relevant accepted material and known source limitations justify it.
4. **Verify and publish.** Check source identity, quote, offsets and literal values or units where possible in Python. Every published claim still requires an individual semantic verdict. Send the smallest evidence set that covers all conditions and necessary spans. Verify central study facts, headline numerical findings, material exceptions, explicit limitations and potential contradictions first. A field can display several independently verified results with separate citations and verdicts. Preserve pending, rejected and unresolved items in the audit ledger.

| Field | Profile contents |
| --- | --- |
| Problem | Study question, target and scope, with motivation as context. |
| Methods | Proposed procedure, baselines or arms, and relevant settings. |
| Datasets | Actual data used with splits or conditions when reported. |
| Metrics | Measures, units and evaluation setup. |
| Findings | Distinct outcomes with comparators, operating points, qualifiers and citations. |
| Limitations | Author-stated limitations or scoped exceptions. Report parser and reading coverage separately. |

Reuse the existing provider adapter, strategy checkpoint store and SQLite budget ledger. Version the proposed prompt, response contract, manifests and checkpoints. Parser, token chunking, retrieval policy and model settings carry forward.

## Resource analysis

The application applied a 12-call, 40,000-input, 8,000-output and 180-second ceiling per paper and strategy. The batched comprehensive runs spent 4–7 reading calls per arm. All four stopped below 12 total calls. Output accounting, phase reservations, deadlines and inference failures constrained them. Three reading attempts lacked usage telemetry and retained their reservations. One reported 1,502 output tokens and was rejected. Across 19 reading calls that reported output, the median was 1,028 tokens and the 90th percentile was 1,295. Reading median latency was 18.8 seconds across 22 attempts. The original 39 individual verdicts used a median of 451 input and 14 output tokens and took 9.7 seconds per successful call. Keep a compact per-request default and give reading a larger cumulative allowance. [Pilot usage and coverage](../../evaluation/results/engine2-batched-pilot.json)

Offline, the existing manifest planner, response schema, 8,000 context ceiling and UTF-8 wire-size guard reconstructed 23 reading requests for Adam and seven for Pruning. With shorter request-local IDs in the same payload, the counts fell to 18 and six at 1,500 output tokens. Reserving 2,000 for every request increased them to 21 and seven. These are packing results against 33,424 and 11,216 accepted characters. Repack with the actual new schema and instructions before running.

Read-only inspection of OmniRoute confirmed one active ChatGPT OAuth connection with the direct plan-use scope and no upstream API key, combos or active combo mappings. The local ledger held 104 Luna usage records with no recorded dollar cost or billing unit. The prior pilot verified workspace credits were unavailable. Remaining included allowance was not measured in this audit. OpenAI documents that plan sharing can draw from eligible included usage or purchased credits according to workspace controls, and that consumption depends on the task. The owner authorized use of this configured route. Stop on a payment or quota refusal. No manual billing confirmation is required. [Plan sharing](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites) · [Business usage limits](https://help.openai.com/en/articles/12003714-chatgpt-business-models-and-limits)

### Proposed ceilings for one field-centric run per paper

| Scope | Reading calls | Individual checks | Targeted RAG calls | Total calls | Input tokens | Output tokens | Wall time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Adam | 24 | 12 | 2 | 38 | 90,000 | 45,000 | 15 min |
| Pruning | 9 | 10 | 2 | 21 | 45,000 | 20,000 | 8 min |
| Both papers | 33 | 22 | 4 | 59 | 135,000 | 65,000 | 23 min |

Call limits include retries, splits and failed attempts. Reserve reading capacity first. Allow up to 65,000 input and 37,000 output tokens for Adam reading and 30,000 input and 14,000 output for Pruning reading. Of the remaining tokens, cap RAG at 8,000 input and 3,000 output per paper and reserve the balance for verification. Keep the 8,000 request context guard, one request in flight and six requests per minute shared across papers. Use a 35-second timeout bounded by the remaining stage deadline. Start with a 1,500 accounting ceiling per reading or RAG call, allow up to 2,000 for a justified dense reading retry, and reserve up to 192 for an individual verdict. Apply a 32-token wire margin below the accounting cap. Charge missing telemetry at reservation and stop on route mismatch, quota or rate-limit refusal, missing usage on a successful reply, or a hard usage overrun. Use the existing chatgpt/gpt-6-luna route with paid fallback prohibited.

## Approval and acceptance

After approval, verify offline consolidation against the audited facts, wrong-version citations, numeric near-matches, negations, contradictions, incomplete reads and restarted calls. Then use only the same two frozen paper versions. Establish paper-level reference items from the originals and grade outputs blind to strategy where possible. Compare with the saved individual-verification and batched runs and report the budget differences. Aim to read all accepted text and investigate coverage below 90% on either paper. Report field accuracy, unique supported findings recovered, unsupported published claims, omissions during consolidation, citation integrity, pending claims, and phase-specific calls, actual tokens, reservations, missing telemetry and wall time. Every published claim must have correct version-bound citations and a supported individual verdict. Keep the fresh 18-study cohort sealed.

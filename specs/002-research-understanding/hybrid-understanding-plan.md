# Implementation and evaluation plan for hybrid research understanding

Status — Approved for offline implementation · 2026-12-10. Live inference requires separate approval.

This plan implements the [architecture amendment](hybrid-understanding-amendment.md). The current retrieval-first worker remains the control. The document parser, hybrid retriever, and MiniLM settings stay fixed during the comparison.

## Implementation sequence

| Stage | Work and exit check |
| --- | --- |
| 1. Freeze the comparison and contracts | Add the three strategy IDs, batch/slice manifest, structured claims, coverage ledger, and evaluation rubric to the Engine 2 specifications. Preserve old profile readers and fixtures. Prepare independent claim labels on the inspected datasets. Check that all three strategies can be scored under the same atomic-claim rules. |
| 2. Implement comprehensive batching offline | Add an ordered canonical-text reader, tokenizer-aware batch planner, and batch extraction adapter test double. Assert exact offsets, valid region boundaries, deterministic order, overlap accounting, full request token accounting, and correct handling of long, partial, abstract-only, and metadata-only sources. |
| 3. Implement checks, merge, and restart | Add citation resolution for slices through the same canonical source checks used by RAG, a semantic support port, deterministic claim merging, conflicting-claim retention, and an additive SQLite migration. Test wrong scope, same text from another version, duplicate overlapping claims, conflicting values, malformed or clipped JSON, no available support verdict, and interruption before and after dispatch. |
| 4. Implement the three strategy runners | Keep A on the existing retrieval-first path. Add B and C through the Engine 2 worker, with C invoking the locked RAG path only for recorded triggers. Exercise the normal worker entry point with offline fixtures and verify that resumed runs do not issue duplicate calls or add study counts. |
| 5. Qualify one inference adapter | Reuse OmniRoute's local transport and route checks where possible. Keep the Engine 1 planner and Engine 2 extraction contracts separate. Test JSON/schema handling, exact route validation, finish state, usage parsing, token limits, and timeout/retry accounting against mocked gateway responses. After separate live approval, send a public synthetic request to check those capabilities and estimate pilot costs before sending paper text. |
| 6. Run diagnostic comparisons and lock | Run the paired A/B/C checks on inspected papers after inference approval. Review scored outputs blinded to strategy, select an operating policy, and record its hashes and limits. Keep the fresh 18-study set sealed throughout this work. A separate validation run can follow the lock. |

Likely code changes belong in `src/research_gap/understanding/` for batch planning, adapter contracts, validation, merging, orchestration, and the per-job ledger. Reuse `rag/provenance.py` and extend canonical source resolution only where a batch slice needs it. Keep evaluation scoring outside the runtime worker. Use additive database tables for batch manifests, call attempts, claim records, and span coverage, with fresh-database and legacy-copy checks. Retain the existing `ExtractionModel.propose` adapter and per-field checkpoint flow for retrieval-first and old jobs.

### Initial calibration limits

Proposed pilot ceilings are 4,000 source tokens per batch, a 1,500-token output allowance, and at most 8,000 tokens for the complete input plus reserved output, capped further by the verified route limit. Start with at most 12 LLM calls and 60,000 combined charged or reserved tokens per paper, shared by extraction and support verification, subject to lower job-wide caps. In C, reserve up to three of the 12 calls for targeted follow-ups and use the remaining allowance for document batches. Record document batches skipped because of this reservation. Use bounded retries inside the same budget. Wall time, input/output limits, and monetary ceiling are configurable and require calibration/approval before paid inference. The runner should calculate dispatch reservations from the actual request, rather than multiply all of the limits together.

## Matched extraction comparison

The follow-up pilot compares the original individual verifier against a verifier that checks several deduplicated claims in one request. Read or retrieve first, reserve verification calls separately, and mark claims without a validated verdict unavailable. Measure unique canonical characters reviewed, exhausted phase budgets, missing usage reports, and accuracy on the same independently scored claims. The existing included-plan ceilings and sealed cohort apply.

| Strategy | Evidence supplied to extraction | What it measures |
| --- | --- | --- |
| A · Retrieval-first | Current field queries, bounded expansion, and exact locked hybrid RAG passages. | Current operating point. Preserve its single-claim-per-field behavior in the primary comparison. |
| B · Comprehensive | Ordered, independently cited batches of accepted paper text. Each batch asks for all six fields. | What broader document coverage recovers under the same overall budget. Apply the shared support check to the submitted evidence. |
| C · Comprehensive plus targeted RAG | B's batches plus scoped retrieval when a field is unresolved, a claim needs further support, or evidence may contradict it. | Incremental value and cost of targeted follow-up. |

Run all arms on the same paper versions and canonical snapshot with the same pinned model/route, reasoning settings, extraction rubric, verifier, and overall limits. Keep prompts and response schema revisions in every run artifact. Use the native outputs in the primary comparison and report their cardinality explicitly. Also score the first accepted claim per field in each arm and, if warranted, run a separate retrieval-first multi-claim diagnostic to distinguish evidence-path effects from the one-claim output limit. That diagnostic does not redefine A. Measure actual consumption under equal ceilings and show how quality changes with additional budget where tested. Randomize execution order across papers or rotate A/B/C to reduce warm-cache and provider load effects. Freeze all acquisitions and allow inference traffic only to the approved endpoint.

Give each arm a new analysis scope and budget ledger. Keep its replies and checkpoints isolated from the other arms. If C's reserved follow-ups reduce document coverage compared with B, report that difference with the quality and cost results.

### Labels and scoring

Use the frozen five-paper pilot for development and the previously inspected 12 papers for a paired diagnostic comparison. The existing labels show where particular passages occur. Create a separate extraction reference set with atomic claims, scope and qualifiers, supporting source spans, equivalent alternative spans, explicit negatives, and conflicts. Independently label paper-level unknowns and extraction gaps. Have reviewers blind to strategy grade claims and resolve disagreements. Record where overlapping studies or inspected labels limit independence. Keep the 18-study cohort unopened for strategy selection, prompt edits, or calibration.

| Metric | How it is scored |
| --- | --- |
| Field extraction accuracy | Compare each field outcome and accepted values with the paper reference. Count a field correct only if its required outcomes and qualifiers match and it contains no material false claim. Report all applicable fields and accuracy among decided fields separately. |
| Claim completeness | Unique correctly recovered reference claims divided by unique reference claims. Report both end-to-end and conditional on the reference being present in accepted text. Count repeated chunks and paraphrases once. |
| Unsupported claim rate | Unsupported or contradicted claims divided by proposed claims and by published claims, reported separately. Track abstentions and unresolved support checks so rejection cannot inflate accuracy silently. |
| Citation correctness | Exact identity and offset resolution over citation references. Independently grade whether the cited evidence supports the claim and whether multi-span citations cover all material qualifiers. |
| Latency | Per paper and per strategy p50/p95 wall time, including timeouts and retries. Break out document batching, inference, verification, and targeted retrieval. |
| Tokens and estimated API cost | Report actual billed input, cached input and output/reasoning tokens where exposed, plus conservative reserved cost for unresolved calls. Show call counts, token counts, per-paper totals, and the rate-card revision. |

Report all six fields, structurally valid but semantically wrong citations, omissions and contradictions, failures on partial sources, and paired per-study differences. Separate runnable acceptance with mock replies from actual language-model quality. Select a final policy on the inspected data using supported claim completeness, error rates, and cost/latency together. Freeze the chosen strategy, prompt and schema digests, source and retrieval policies, model identity or declared route limitations, budgets, and scoring rules before opening the fresh cohort.

## Provider options

| Option | Proposed role and approval conditions |
| --- | --- |
| **Existing OmniRoute with Luna 6** | Recommended for the initial controlled comparison. The repository's concrete model ID is `chatgpt/gpt-6-luna`. Match it to the user's configured Luna 6 route before a live request. Restrict Engine 2 to that single route and refuse automatic model substitution. Use the same route for A, B, and C, and check the reported served identity on every response. If no immutable backend revision is reported, record the reproducibility limit. Confirm schema support, effective context and output limits, truncation reporting, usage categories, upstream data handling, and route-specific billing before dispatch. [Existing gateway configuration](../001-research-discovery/verification.md#use-omniroute-for-query-planning) · [OmniRoute API reference](https://github.com/cheaper-inference/OmniRoute/blob/release/v3.8.55/docs/reference/API_REFERENCE.md#api-key-permissions) |
| **Local Ollama** | Optional offline comparator through the same Engine 2 contract, with a separately approved model digest and local runtime benchmark. Local Ollama can request JSON-schema output. Report local time, memory and compute separately from hosted API charges. Run all three arms again if Ollama is selected for a separate comparison. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs) |
| **Direct metered API** | Optional separate provider comparison, for example OpenAI's documented `gpt-5.4-mini-2026-03-17` snapshot with structured outputs. Published standard rates on 2026-12-10 were $0.75 per million uncached input tokens, $0.075 per million cached input tokens, and $4.50 per million output tokens. At 40,000 uncached input and 8,000 output tokens, the illustrative cost is $0.066 before any surcharges. These rates do not apply to the user's OmniRoute account. [OpenAI model and pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini) |

OmniRoute runs locally as a gateway. Its upstream route may receive the selected paper text. Before sending papers, confirm what that route permits and how it handles the text, including retention and logging. Gateway no-log/no-memory/no-cache request flags apply at the gateway and do not establish upstream policy. Calculate cost from the route's confirmed rates and returned usage. If it uses a plan, quota or credit balance, report known usage and the applicable billing basis. Use `unknown` for an unverified marginal cost. Keep credentials in the existing local configuration and out of experiment artifacts.

The amendment, offline implementation sequence, and OmniRoute provider preference are approved. Enabling paid inference or transmitting paper text through a live route requires separate approval.

## Proposed first live pilot

Use the existing `chatgpt/gpt-6-luna` OAuth route in included-plan mode. Verify the active gateway route and workspace credit status before dispatch. Run at most two synthetic public requests to check exact served identity, structured extraction and support schemas, finish behavior, and token usage. Use a conservative request bound and a fixed 8,000-token local context ceiling. A gateway that reports an alias can be studied under that alias with its reproducibility limitation stated.

After qualification, run all three strategies on two already inspected papers. Use *Adam* (`arxiv:1412.6980v9`) to exercise a known extraction gap and *Pruning Early Exit Networks* (`arxiv:2207.03644v1`) as a smaller paper. Prepare an independent field/claim reference and blind review before scoring. Reuse their frozen paper versions, accepted canonical artifacts, and locked Chroma/FTS5 policy. Both papers have partial extraction, so label findings outside accepted text separately.

| Ceiling | Proposed limit |
| --- | --- |
| Per paper and strategy, including retries and verification | 12 calls, 40,000 input tokens, 8,000 output tokens, 180 seconds |
| Per call | 30-second timeout, 1,500 output tokens, and 8,000 total context tokens or the verified lower route limit |
| C targeted follow-ups | Up to three calls within the same 12-call and token ceilings |
| Both papers and all arms | Up to 72 calls, 240,000 input tokens, and 48,000 output tokens, plus the separate two-request qualification |
| Rate across both papers and all arms | At most six requests per minute, with a single request in flight |

Calls consume the verified workspace's included usage. Stop on a gateway quota or rate-limit refusal, a served-model mismatch, missing usage accounting, or a sustained schema or truncation failure. Review quality, coverage, latency, tokens, and workspace allowance before processing the entire diagnostic dataset.

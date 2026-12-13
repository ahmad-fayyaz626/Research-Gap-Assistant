# SPEC-002 — Engine 2: Research Understanding

- **Status:** Implemented and integrated with Engine 3 and the [decision-first fast path](../platform/decision-first/spec.md), which uses sentence-reference screening and the on-demand reader for targeted checks and limitation reads. Live Engine 2 uses the approved included OmniRoute Luna route. Production acceptance remains open.
- **Roadmap:** Milestone 5, after Milestone 4 provides document processing and evidence retrieval

## Start here

Engine 1 **finds studies**. Document processing **turns a permitted source into searchable passages**. Engine 2 **reads those passages and builds a paper profile**. Engine 3 uses the profiles to compare studies.

| File | Use it to |
| --- | --- |
| [plan.md](plan.md) | Understand the full flow, contracts, and module boundaries. |
| [tasks.md](tasks.md) | Assign work and merge changes in dependency order. |
| [verification.md](verification.md) | Run the acceptance checks and record results. |
| [developer-guide.md](developer-guide.md) | Set up the local environment, operate Engine 2, and consume its evidence in Engine 3. |

## Input and output

The batched verifier returns a separate cited verdict for each claim. Exact citation validation, duplicate removal, phase budgeting, and coverage accounting are deterministic.

The production individual verifier checks cited numbers, explicit comparators and scope phrases before semantic verification. An on-demand verdict of `partially_supported` lists the uncovered clauses and permits one evidence-anchored narrowing attempt within the original budget. Only the exact wording with `fully_supported` and valid citations enters the verified handoff count or provides a verified basis for a gap. Historical `supported` verdicts stay in their saved results and do not qualify for the new handoff.

On-demand reading places same-page continuation chunks ahead of ordinary surrounding context when a ranked chunk appears to end mid-sentence. Each chunk retains its own exact citation. A single claim can cite both a metric definition and its result, or both parts of a split result, in the same request.

The individual verifier also checks its supported metric vocabulary before inference. A missing metric term yields partial support with the missing term listed. For full support, each clause must have an exact substring from its cited passage and identify any controlling condition within that span. The handoff requires those clause proofs for a model-verified claim.

The [approved amendment](hybrid-understanding-amendment.md) adds separately configured retrieval-first, comprehensive, and hybrid comparison runs. Each run persists its own budget, exact source citations, verified claim inventory, and examination coverage.

The input is one session-scoped study with the exact indexed document version or a recorded source limitation. The output is a paper profile covering the research problem, methods, datasets, metrics, findings, and limitations. Each factual value links to the passage that supports it. The output also tells the next engine which source was examined, which fields remain unknown, and why any analysis was incomplete.

| Requirement | Observable behavior |
| --- | --- |
| RU-01 · Source identity | Keep the session, study, paper version, and document identity throughout analysis. Fail safely on a mismatched reference. |
| RU-02 · Paper-scoped retrieval | Generate deterministic queries from the field and the paper's own execution metadata. Retrieve candidates within the chosen version with BM25 and BGE Small. When the first evidence window is insufficient, broaden within the stored candidate order. A separate bounded review interface returns validated paper text with exact offsets and its coverage status. |
| RU-03 · Grounded extraction | Accept an extracted fact or explicit negative only if the citation resolves to the exact source span and that span supports the statement. Give downstream callers a reason for a rejected claim. |
| RU-04 · Unknowns | Distinguish `unreported` in fully reviewed material from `insufficient_evidence` caused by incomplete extraction, indexing gaps, or retrieval misses. Record representation identity and unavailable or partial pages. An abstract supports only what it explicitly states. Metadata-only input cannot produce content facts. |
| RU-05 · Durable handoff | Save one validated profile per analysis of a study/version and its coverage outcome. Persist ranked passage IDs for each field before dispatch and reuse them on replay alongside settled replies. Resuming does not duplicate fields, profiles, or counter increments. |
| RU-06 · Run coverage | Count a study as successfully analyzed once per run after a validated profile with content-level evidence is committed. Record abstract-only analyses and failures separately. Acquisition owns attempted-study counts. |
| RU-07 · Bounded execution | Record model calls, tokens, estimated cost when available, and elapsed time. Enforce shared limits and report budget, retrieval, or model failures as partial coverage or failure. Other studies can still finish. |

Acquisition and parsing belong to [document processing](document-processing/README.md). Chunking, embedding, and index writes belong to [RAG](rag/README.md). Both are Milestone 4 prerequisites grouped under the Engine 2 folder for planning. Engine 2 analysis itself is Milestone 5. Cross-paper comparison, the graph, gap proposals, and gap decisions belong to later engines. See the [approved architecture](../../ARCHITECTURE.md) and [roadmap](../../ROADMAP.md).

## Comprehensive field-centric escalation

Call `research_gap.understanding.field_profiles.run_field_profiles` with the scoped AcquisitionService, acquisition deadline, existing Chroma path, pinned embedder and chunk configuration, and the qualified OmniRouteExtraction adapter. Construct the adapter with field_settings and the existing Engine 1 credentials. The function reads the completed discovery job in that scope and returns a StrategyRun for C. Resume with identical corpus, model identity, settings and storage. An incomplete acquisition is resumable before analysis.

Read `profile.fields` for the six primary field statuses and `claims` for the full evidence ledger. Publish claims with `fully_supported`, exact clause spans, resolving citations, and an empty `possible_conflicts` list. Retain the source study, version, document, representation, page, region, offsets, and quote. Store partial and unavailable claims for audit. Use `document_read_characters / canonical_characters` for accepted-text reading coverage when the denominator is positive. Inspect parsing and unevaluated pages separately. The 25-study defaults bound comprehensive consumption to 950 attempts and 22,500 seconds per job. Production throughput remains unmeasured.

Run the field-centric worker from the repository root with the pinned embedding weights available locally. Supply the completed job's database, artifact directories and scoped identifiers. The JSON output contains coverage, usage, six primary fields and individually supported claims. The complete candidate ledger stays in the job database.

~~~powershell
python -m research_gap.understanding.field_profiles --database jobs.sqlite --session-id SESSION --job-id JOB --storage sources --vector-path vectors
~~~

Engine 2 reads its limits from RG_ENGINE2_SETTINGS on top of the field defaults. It uses the shared OmniRoute credentials and the single configured Luna route. The project owner authorized this connection without repeated manual billing checks. HTTP 402 and 429 halt dispatch. Unresolved attempts retain their token reservations.

## Reading and verification recovery

Field-centric revision 2 rejects a trusted-route reading reply that exceeds its local output allowance, records the reported tokens, and keeps previously completed work. A multi-slice oversized or incomplete batch can be split once within the existing phase budget. Successfully recovered windows contribute their exact source offsets to reading coverage. Unread windows stay visible. Payment, quota, route and telemetry failures retain their existing protections. The verifier visits each populated field and gives numerical results and qualified comparisons priority within fields. A single experiment must support the exact scope of a published claim.

The worker checks every unique study selected by the scoped Engine 1 job against acquisition outcomes before publishing a batch. Missing source text can produce an unavailable profile. An incomplete handoff reports the missing studies or a resumable acquisition timeout.

### Short-paper packing

The field worker packs up to 24,000 UTF-8 source bytes per reading request subject to a 32,768-token conservative whole-request ceiling. It retains the existing byte-based upper bound and counts the schema, instructions, citation IDs, safety margin and output reservation. At qualification the configured Luna route advertised 872,000 context tokens. These worker defaults can be adjusted independently through RG_ENGINE2_SETTINGS. The prompt asks for the main experimental comparison, conditions and numerical trade-offs together. Individual verification is capped at eight calls per paper and targeted follow-up at one.

## Question-driven screening

> **Decision-first amendment (2026-12-11).** The decision-first runner screens only the 12 top-ranked screenable studies, skipping studies without an abstract and any remaining likely duplicates (same title and author surnames; since the amended RD-05 Engine 1 merges these unless identifiers conflict) without merging them (`screening_v3`, `run_preliminary_profiles(..., sentence_references=True, limit=12)`). The existing `screen` stage keeps its `screening_v2` behaviour. The model cites one to three sentence numbers and the exact quote is cut from the abstract. Batches are sent concurrently, at most five in flight and six per rolling 62 seconds. Acquisition fetches full text only for the top-ranked screened studies until three full-text documents exist and commits the rest from the abstract (`full_text_not_requested`). The `verify` stage remains available as an opt-in escalation. Saved `screening` and `screening_v2` runs replay unchanged. [Decision-first specification](../platform/decision-first/spec.md)

A completed discovery shortlist can be screened directly using its scored paper versions and their title and abstract. The screening stage returns one preliminary profile per study with six explicit fields and exact version-bound abstract spans. It uses the owner's research question to select observations. Preliminary observations are leads for investigation. Verified claims remain the input to factual comparison edges. Acquisition and indexing can run independently under the existing worker lock.

### Running Engine 2

From the repository root use the existing completed Engine 1 database, session ID and job ID.

~~~powershell
python -m research_gap.understanding.field_profiles --stage screen --database jobs.sqlite --session-id SESSION --job-id JOB
python -m research_gap.understanding.field_profiles --stage read-screening --database jobs.sqlite --session-id SESSION --job-id JOB
python -m research_gap.understanding.field_profiles --stage index --database jobs.sqlite --session-id SESSION --job-id JOB --storage sources --vector-path vectors
~~~

Screening sends available titles and abstracts to the configured included OmniRoute route. It stores question relevance separately using local term overlap. The worker submits up to five abstracts per request and caps screening at 25 calls and five minutes within configured token limits. The persisted preliminary contract marks missing or unresolved fields and records exact abstract offsets and hashes. Full-text readiness comes from the index stage's document-version records. Use find_paper_evidence for paper-scoped hybrid field retrieval and the existing verify stage for full reading and individually supported claims. Screened observations carry preliminary_abstract evidence status and cannot serve as verified comparison edges.

### Step 1 field evidence

Expose a status, evidence level and reason for each field. Preliminary and checked profiles expose a principal-result slot with comparator, metric, magnitude and a source quote when available. An absent principal result stays explicit. Preserve old profile data and source references. Compute question relevance separately from abstract extraction. In the individual full-text path select the strongest cited principal candidate before verification and give it the first verification call.

### Step 2 read-only handoff

The handoff returns one record for each scored study version. It reports abstract screening, exact-version full-text availability, active index readiness, verified claim count and field evidence states. It reads saved results without opening the vector index or using Luna. A processed alternate version is identified separately and supplies no claims to the scored version.

### Step 3 screening safeguards

The batch must echo the exact paper IDs and titles. A mismatched batch is rejected. A field or principal result with an inexact quote or an unsupported number is withheld with its reason. A PDF-only study remains no_abstract in screening. The handoff flags it for full-text processing when a PDF is available and the index stage prioritizes it. Alternate acquired versions are flagged explicitly.

### Step 5 bounded on-demand evidence

Engine 2 accepts one named study and a claim or question. The default budget permits three calls and two retrieval iterations on that study. Search uses a named paper version and supplies up to twelve ranked passages plus adjacent context that fits within the request. Saved evidence IDs and completed calls replay from SQLite. The result identifies pending work when a bound or source limitation prevents completion.

### Step 6 verifiable claim wording

The on-demand verifier records a verdict, reason and scope qualifiers. A failed verdict may propose one narrower statement with an exact limiting phrase from the cited passages. The narrower wording receives its own verification call within the request budget. A failed or blocked retry retains cited evidence with evidence_found_unverified. Only wording accepted by a support verdict is returned as verified. A PaperHandoff exposes validate_gap for selected fields and supplies verified explicit negatives from the same saved paper version.

Run a targeted evidence request using the existing indexed job and the same runtime settings on replay.

~~~powershell
python -m research_gap.understanding.field_profiles --stage evidence --database jobs.sqlite --session-id SESSION --job-id JOB --vector-path vectors --study-id STUDY --field findings --question "What was the reported comparison?"
~~~

Use --version-id for an acquired alternate version of the named study. Use --evidence-calls and --evidence-iterations to set the request bounds. The shared job budget remains in RG_ENGINE2_SETTINGS. The stage returns pending work and does not index other papers.

New dashboard screening must accommodate observed five-paper outputs through both screening stages. Preserve validation, call limits and total job budgets.

## End-to-end reliability
Concurrent screening must respect prior dispatches without treating fresh reservations as legacy attempts. Large idea assessments must preserve evidence identity and counterevidence. Unusable verification plans must not silently prevent a bounded counter search. Explain missing coverage and preserve uncertainty.

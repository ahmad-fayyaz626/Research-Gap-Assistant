# 001 — Research Discovery

**Status:** Approved for the first Engine 1 release.

## Start here

Engine 1 takes a research idea, searches OpenAlex, CORE, and arXiv, and gives your teammate one ranked list of studies to process. It explains which searches ran and what might be missing. It does not download or analyze the papers.

1. [Milestone 1](../000-research-foundation/spec.md) establishes the shared data and offline examples.
2. Milestone 2 adds the local job runner.
3. Milestone 3 builds Engine 1 and connects it to that runner. Start with the [task list](tasks.md) once its prerequisites are ready. Use the [plan](plan.md) for detail when you reach a task.

**Outcome.** Given a research idea and explicit constraints, produce a ranked, traceable shortlist of unique studies for document acquisition. A researcher can see how the idea was interpreted, which queries ran, why each study was selected, and where search coverage was incomplete.

## Scope and boundaries

This feature delivers three-source discovery in milestone 3 in the [roadmap](../../ROADMAP.md). New runs target OpenAlex, CORE, and arXiv under one shared budget. Older saved results preserve the original provider history. Follow the [architecture](../../ARCHITECTURE.md) for session isolation, model access, study identity, and shared budgets.

| Boundary | Responsibility |
| --- | --- |
| Job runner → discovery | Supply the session, job, constraints, configuration, and remaining budgets. The existing worker owns execution, progress delivery, and checkpoints. |
| Planner and controller | Interpret the idea and propose queries or revisions. The controller validates the proposals, preserves constraints, and authorizes bounded searches. |
| Discovery provider | Accept a query, filters, and page budget. Return source records, pagination state, and explicit search outcomes. Each adapter handles its source’s metadata, access requirements, pagination, and transport errors. A frozen fixture can implement the same contract. |
| Normalisation, identity, and ranking | Map source records to comparable fields, resolve study/version identity, evaluate eligibility, and rank unique studies against the original objective. |
| Discovery → acquisition | Publish ordered study IDs, exact source/version references, available document locations, and coverage. PDF download, legal access checks for acquisition, parsing, passage retrieval, content extraction, and gap reasoning belong downstream. Discovery consumes no attempted-study slots. |

## Inputs and outputs

**Inputs.** Session and job IDs, original idea, optional user constraints (including dates and language), evaluation settings, initial selection target (default 25), and configured limits for calls, pages, tokens, retries, and elapsed time. English applies to the initial evaluation. A run with no date constraint searches without a publication-year cutoff.

**Outputs.** Persist a session-scoped discovery result containing:

- The original idea, interpreted objective, explicit constraints, inferred search terms, query history, and reasons for revisions or stopping.
- Normalised bibliographic records and provenance linking each hit to the provider, provider work ID, query, and retrieval time. Retain the available DOI, title, authors, publication date and precision, language, venue, publication type, known review status, abstract, version relationships, and access locations.
- An ordered shortlist with stable study IDs, associated version IDs, relevance score or ranking basis, metadata used, and any limitations. Preserve exclusions and ambiguous duplicate matches with reasons.
- Coverage counts for retrieved hits, distinct provider records, resolved studies, and selected studies. Record skipped records, failed or truncated requests, remaining shortfall, and completion status. Keep search completion distinct from selection size: a completed search can return zero, and an interrupted search can already contain 25 eligible studies.

## Functional requirements

| ID | Required behaviour |
| --- | --- |
| RD-01 | Validate the idea and constraints before external calls. Return an actionable input error for empty text or contradictory dates. Extract the research problem, concepts, and stated context, preserving the user's wording. Record synonyms and inferred methods separately from hard constraints. Apply the clarification policy below. |
| RD-02 | Generate a bounded set of distinct academic queries covering core terminology and plausible scholarly synonyms. Associate each query with the facet it explores. Inspect returned counts and relevance. When results are sparse or off-topic, revise inferred terms within budget; preserve explicit constraints. Stop on sufficient coverage, exhausted budget, or repeated queries with no progress. |
| RD-03 | Search all three sources through their adapters. Give each an initial search opportunity before spending the remaining budget on retries or extra pages. Record each source’s actual filters, outcomes, and any unattempted searches. Apply explicit constraints locally when the provider cannot enforce them. Keep unverifiable constrained records identifiable and outside the confirmed shortlist. |
| RD-04 | Normalise identifiers, dates, publication types, and available abstract text while retaining source identities. Preserve unknown values and original date precision. Missing abstracts permit title-based ranking. Missing DOI permits identification by provider ID. Missing access locations do not establish that a study is irrelevant or inaccessible. Never infer peer review from the presence of a DOI. |
| RD-05 | Collapse repeated IDs within their provider namespace. Match equivalent normalised DOIs and verified external identifiers across sources. Group a recognized preprint and publication under one study while retaining both versions and their provenance. Merge two versions whose normalized titles are identical and whose sets of author surnames are identical, unless their DOIs or arXiv IDs conflict (amended 2026-12-11 with owner approval: the live run showed CORE copies without DOI of arXiv papers taking 5 of 25 shortlist slots). Flag every other title match (different, partial or missing authors, or conflicting identifiers) for review without merging it. Preserve all query-to-record links after deduplication. |
| RD-06 | Rank eligible studies by topical relevance to the original idea using available title and abstract text. Proposed baseline: local Sentence Transformers similarity with a stable study-ID tie break. Record ranker version, text fields used, and score. Flag title-only rankings. Exclude records lacking rankable text or traceable identity with a recorded reason. |
| RD-07 | Select in descending relevance order from the pooled, deduplicated studies up to one run-wide target. A shortfall after bounded search yields a smaller list and explanation. Never pad it with duplicates or records known to be irrelevant. The acquisition stage retains the shared ceiling of 45 attempted studies across initial and verification work. |
| RD-08 | Bound retries for timeouts, rate limiting, and temporary provider errors. Respect provider retry guidance within the remaining time. Surface permanent request or credential errors without repeated retries. Keep usable earlier pages on later failure. Continue with healthy providers and label incomplete coverage even when the target is met. An outage across all three before any successful page yields failed coverage. Three completed empty searches yield complete coverage with zero selections. Apply the planner fallback below if needed. |
| RD-12 · Preprint records (approved 2026-12-11) | After ranking, a shortlisted study whose records carry an arXiv ID but include no arXiv record gets arXiv's own record, fetched for all such studies in **one** `id_list` request. The request is journaled like a search (it counts toward the provider-call budget, respects arXiv's 3-second spacing and replays without a new request). Only records whose arXiv ID was requested are kept, and they join a study only through the RD-05 grouping, so a conflicting identifier stays separate and is flagged. Ranks, scores and study IDs do not change. The request may take up to 20 s and is retried once on a transient error (live run 6 timed out at 8 s for nine IDs); an arXiv `Retry-After` is waited out only if it fits in the remaining discovery time, otherwise the lookup stops (live run 7 received HTTP 429). A 429 without `Retry-After` is followed by a fixed 10 s pause before the retry, under the same budget rule (live run 10: the retry left 0.7 s after a 429 and was refused again). The arXiv PDF that OpenAlex lists for a merged work is not used in place of a failed lookup: acquisition records the exact version it reads, and that PDF is the arXiv preprint, not the OpenAlex version. Reason: in a live run the decisive study had only its published OpenAlex record, so its free arXiv PDF could not be attributed to any version and was never acquired. |
| RD-09 | Publish stage progress and persist results through the session-scoped job/storage interfaces. On replay, reuse committed work and preserve identity, provenance, and usage without double-counting. Record calls and elapsed time, plus model tokens and estimated cost where applicable. Protect credentials and keep private inputs out of routine logs. |

## Acceptance criteria

Exercise these cases through the discovery stage with frozen provider responses, a controlled planner, and a fixed ranking configuration. Live smoke checks exercise each provider separately.

| Case | Observable result |
| --- | --- |
| Intent and revision (RD-01–03) | An idea with explicit dates yields distinct topical queries within those dates. A sparse first response leads to a revised query using a synonym. An unconstrained run adds no date filter. Empty input and reversed dates trigger zero external calls. |
| Metadata gaps (RD-03–06) | A title-only record with a provider ID and no DOI is rankable and labelled. A record with unknown year stays outside an explicitly date-limited shortlist. A metadata record missing usable ranking text is counted with a skip reason. Unknown review status stays unknown. |
| Study identity (RD-05) | A fixture contains a repeated hit across two queries, DOI spelling variants, a linked preprint/publication pair, and two unrelated papers with similar titles. Repeated hits and linked versions each yield one study slot, both versions remain inspectable, and the unrelated papers remain separate. |
| Ranking and selection (RD-06–07) | In a labelled fixture with more than 30 eligible studies, a directly relevant paper outranks a known off-topic distractor. The shortlist returns the configured number when enough relevant studies exist. Replaying the frozen run preserves order, including ties. Report Precision@K against team labels for pilot calibration. |
| Shortfall and failures (RD-02–03, RD-07–08) | Seven eligible studies after exhausting bounded search yield seven selections. Successful empty searches report zero results. A rate limit followed by success recovers within budget. A permanent credential error stops calls that require those credentials while the other adapters continue. A timeout after a successful page preserves that page and marks incomplete coverage. |
| Source resilience (RD-03, RD-05, RD-07–08) | Rotate the failed source and then the sole healthy source. In each case rank the union of usable pages, report each source’s outcome, and mark coverage partial. If the same study is returned by all three, select it once and retain three provenance links. Test all three failing before any successful page and all three succeeding with no hits. |
| Preprint records (RD-12) | A shortlisted OpenAlex record carrying an arXiv ID gains the arXiv version from one lookup; a looked-up record with a conflicting DOI stays separate and is flagged; an unrequested record is ignored; replay makes no second request. |
| Recovery and isolation (RD-09) | Resume after a committed page. No duplicate hits, study memberships, charges for committed calls, or shortlist entries appear. A second session cannot retrieve the first session's results. Discovery leaves attempted and successfully analysed counters unchanged. |

## Approved defaults

1. **Selection size.** Target 25 studies across all sources by default, configurable from 20 to 30. A target of 30 leaves up to 15 additional unique acquisition attempts under the global cap.
2. **Ambiguous intent.** Ask a focused clarification question before searching when interpretations would materially change the corpus.
3. **Planner outage.** After bounded retries, use deterministic keywords from the original idea, preserve explicit filters, and label the degraded search.

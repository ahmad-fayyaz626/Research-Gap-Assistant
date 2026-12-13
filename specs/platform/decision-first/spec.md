# P2 — Decision-first fast path

**Status:** Approved by the project owner on 2026-12-11. It amends Engines 2–4. DF-01 to DF-09 are implemented and tested offline. Live runs 4–12 are recorded in [verification.md](verification.md). The budget was amended on 2026-12-12 (18 calls, 8 of them reserved for gaps). Open work is listed in [tasks.md](tasks.md).

**Run it.** Submit the idea (`POST /research/jobs` or `JobRepository.submit`), then run:

```powershell
python -m research_gap.jobs.worker --database DB --discover --once
python -m research_gap.gaps --database DB --session-id S --job-id J --storage DIR --vector-path DIR
```

The second command prints one JSON progress line per stage to standard error and the `DecisionResult` (verdict, quotes, literature gaps, per-stage usage) to standard output. Re-running it replays every stage with zero Luna calls. `--through compare` stops after the Engine 3 snapshot without a decision call.

## Why

The system answers one question for a research idea: *is there a gap, or has it been done?* A live run on 2026-12-11 showed that the comprehensive reading path cannot meet that need. Discovery took 48 s and abstract screening 231 s, PDF acquisition and indexing took 370 s, and comprehensive reading used 165 Luna calls in 34 minutes before it was stopped. Luna is limited to six calls per minute, so the number of calls sets the waiting time.

The design follows Scideator ([arXiv 2409.14634](https://arxiv.org/html/2409.14634v4)). Scideator judges novelty from the titles and abstracts of the ten most relevant papers, "due to latency constraints". One decisive counterexample is enough to answer *not novel*. A gap, which is a claim about absence, can never be proved by abstracts. It stays tentative until decisive claims are verified in full text.

## Decisions

| ID | Decision |
| --- | --- |
| DF-A | The default path is decision-first. Comprehensive reading (`verify`) becomes opt-in and never blocks the answer. |
| DF-B | Abstract evidence enters Engine 3 as the `abstract_stated` tier. It is labelled, cited, and can support only *tentative* gaps or a *not novel (abstract)* verdict. |
| DF-C | Screening covers the top **12** studies of Engine 1's ranking (configurable 10–15). Discovery still selects 25. The rest are reported as *found, not screened*. |
| DF-D | Engine 4 is built decision-first. It returns one verdict, at most **3** candidate gaps, and targeted verification requests. **Amended 2026-12-11 (owner):** the verdict no longer ends Engine 4. Every run also returns up to **5** literature gaps under the Engine 4 specification (GD-01 to GD-07), whatever the verdict (DF-09). |
| DF-E | Full text is fetched only for the top-ranked screened studies until **3** full-text documents are obtained, and at most **6** studies are tried. Other screened studies are committed from their abstract without a download (`full_text_not_requested`). |

## Measured basis (Phase 0, 2026-12-11)

The 24 abstracts of the live job were screened twice on the included Luna route, in five batches each. Five batches were sent at once in both cases.

| Format | Wall time | Mean call | Mean output tokens | Observations kept | Rejected |
| --- | --- | --- | --- | --- | --- |
| Quote copying (`screening_v2`) | 35.1 s | 31.0 s | 1,512 | 62 fields, 18 results | 3 |
| Sentence references (`screening_v3` probe) | 34.3 s | 26.4 s | 1,159 | 83 fields, 18 results | 12 (10 non-adjacent references, 2 numbers) |

The gateway accepted five concurrent calls with no rate-limit error. Concurrency is the main gain: the same 24 abstracts took 231 s when sent one at a time. PDF parsing took 254 s of the 370 s index stage, about 30 s per PDF.

## Requirements

| ID | Required behaviour |
| --- | --- |
| DF-01 · Ranked subset | Screen the top *K* screenable studies by `RankedStudy.rank`, `K` = 12 by default and 10–15 allowed. A study whose scored version has no abstract does not take a slot. Neither does a likely duplicate of a higher-ranked chosen study: a version with exactly the same normalized title and the same set of author surnames (amended 2026-12-11 after the live run, where 4 of 12 slots went to 3 unlinked CORE copies and 1 abstract-less record). Studies are never merged by this rule. Studies outside the subset are committed from their abstract without a network request, appear as Engine 3 rows with `screening_not_run`, are listed as *found, not screened*, and are not shown to the reasoner. |
| DF-02 · Sentence references | Split each abstract deterministically into sentences with exact offsets. The model cites one to three sentence IDs per observation; the quote is the exact contiguous abstract text from the first to the last cited sentence. An unknown or out-of-range ID, a span longer than three sentences, or a number that is absent from the span withholds that observation with its reason. An observation that only states an absence ("no explicit limitations", "not mentioned", "none") is withheld as `absence_statement` (added 2026-12-11 after live run 6, where such a statement became a limitation). Existing `screening` and `screening_v2` results replay unchanged. |
| DF-03 · Bounded concurrency | Up to `burst` calls (default 1, fast path 5) may be in flight together. No more than six dispatches occur in any rolling 62-second window. Every dispatch time is persisted before network I/O. A payment or quota error stops all further dispatch. |
| DF-04 · Decisive full text | Acquire full text in rank order among screened studies that have an open PDF location until 3 full-text documents are committed or 6 studies have been tried. The fast path parses natively without the layout re-parse (`fallback_pages=0`): in the live run that re-parse added no characters and cost about 40 s per PDF. Native gaps stay recorded. Commit the remaining screened studies from the scored abstract with `failure_reason="full_text_not_requested"`. A study committed this way is never described as lacking an open PDF. |
| DF-05 · Abstract tier | A screening observation whose span resolves against the discovery abstract produces an `abstract_stated` matrix cell, a claim node and an edge marked `tier="abstract"`. It never produces normalized labels, entity edges, verified support counts, conflict sides or an established gap. A verified claim always outranks it. |
| DF-06 · Decision | One reasoner call returns `not_novel`, `gap_candidates` or `insufficient_evidence`. `not_novel` names one counterexample study whose cited evidence matches the idea's purpose, mechanism and evaluation. Each of at most 3 candidates states the gap, a research question, its cited evidence IDs and its attribution. A deterministic validator rejects uncited, out-of-snapshot, unknown-cell-only or universal-absence proposals. Each evidence item is shown with its full value and a quote cut at 400 characters; if the request would exceed the context, the quote cut drops to 250, then 150 characters, never removing an item (amended 2026-12-12: in live run 11 a 12-study brief with 48 abstract items and a 4,000-token output reserve was refused as `context_limit` without a call). |
| DF-07 · Targeted verification | For each accepted counterexample or candidate, issue bounded on-demand evidence requests to cited studies that have indexed full text, within a shared limit of 6 calls, further reduced so that 8 calls stay reserved for literature gaps (amended 2026-12-11, was 8 calls with no reserve). Rebuild the comparison snapshot afterwards. A counterexample is *verified* only with a fully supported on-demand claim that confirms what its check's question asks: one batched judgement call inside the 6-call cap rates each fully supported claim `confirms`, `partly`, `contradicts` or `does_not_answer`, and only `confirms` counts. A check therefore runs only when 3 calls are left (2 for the check, 1 for the judgement), and without a usable judgement nothing is confirmed (amended 2026-12-12, DF-T8: in live run 12 the claim "the policy has a threshold structure" was counted for the question "does it adapt to remaining battery energy?"). A candidate's own verified basis needs the same confirmation. A gap is *established* only under the architecture rule: fully supported claims from at least two distinct studies and passing handoff validation. Otherwise it stays tentative. |
| DF-08 · Runner and progress | One command runs the stages from a completed discovery job. Each stage is replay-safe and reports progress as it completes. The result records the verdict, its evidence tier, every quote and location, studies screened and not screened, Luna calls, tokens and elapsed time per stage. |
| DF-09 · Literature gaps | After the verdict, extract grounded signals from the final snapshot (author-reported limitations, corroborated explicit missing evaluations, Engine 3 conflict pairs; never unknown cells). One synthesis call proposes at most 5 scoped gaps citing signal IDs. A deterministic step rejects unknown signals, worldwide-absence wording and duplicates, and downgrades a borrowed `author_reported` label. One support call judges whether the cited quotes state each claim and rationale; only `supported` survives. Gaps are ranked `conflict_driven`, `moderate`, `tentative`, capped at 5, and stored as `CandidateRevision`s for Engine 5. Before the signals, if at least 4 calls are left, the stage reads the stated limitations or future work of screened full-text studies through Engine 2's on-demand reader (counterexample first, then by rank), keeping 2 calls for synthesis and support, and rebuilds the snapshot if any read ran. The stage uses the calls left under the 18-call cap, and the decision's checks never take the 8 calls reserved for it, so it has at least 8 unless screening and the decision alone used more than 10 (amended 2026-12-11 from a 15-call cap without a reserve: run 9's gap stage got 2 calls and could read no paper; run 8 found 2 supported gaps with 8); if no call is possible or the model fails, labelled `signal_fallback` candidates come from the signals. The result replays with zero calls. |

## Budget targets

| Stage | Luna calls | Target time |
| --- | --- | --- |
| Discovery (Engine 1) | 1 | about 50 s |
| Screening, 12 studies in 3 concurrent batches | 3 | about 35 s |
| Decisive acquisition and indexing | 0 | about 90 s |
| Comparison (Engine 3) | 0 | seconds |
| Decision | 1, plus 1 retry | about 30 s |
| Targeted verification | at most 6, and never into the gap reserve | about 70 s |
| Literature gaps (DF-09) | 8 reserved (2 for synthesis and support, up to 6 for limitation reads of 2–3 papers), plus any calls left | 25–110 s |
| **Total** | **at most 18** | **about 5 to 6 minutes** |

Acceptance: a decision with literature gaps within 6 minutes at the 95th percentile, at most 18 Luna calls in the fast path, zero Engine 3 invariant violations, and every *not novel* verdict backed by a quoted counterexample.

Measured (DF-T9, 2026-12-12): 10 live runs on 5 ideas, all completed. The 95th percentile was 308 s from submission to result, and the most fast-path calls any run used was 17. Every run returned literature gaps. No verdict reached the verified tier, mostly because the decisive study had no full text; see [verification.md](verification.md) and DF-T11.

## Unchanged

Exact study and version scope, immutable citations and corpus snapshots, distinct `unreported`, `insufficient_evidence` and `unavailable` states, the Luna-only route, six calls per rolling minute, one active analysis per database, the 25 and 45 study budgets, and the rule that abstract-only gaps stay tentative.

## Dashboard coverage
New interactive jobs screen up to 15 ranked abstracts and seek eight full texts among up to 15 eligible studies. Retain inaccessible studies with explicit coverage limits. Keep evidence rules, control runs and existing jobs unchanged.

## Actionable verification
Distinguish initial idea support from independent literature decisions. Use readable cited evidence where relevant, preserve conflicting results and unknowns. Pending, interrupted and completed jobs must be distinguishable.

## End-to-end reliability
Concurrent screening must respect prior dispatches without treating fresh reservations as legacy attempts. Large idea assessments must preserve evidence identity and counterevidence. Unusable verification plans must not silently prevent a bounded counter search. Explain missing coverage and preserve uncertainty.

A visibly truncated initial claim must never be treated as a complete claim. Preserve the source reply for audit.

Each literature candidate should describe an open issue connected to its proposed question. A reported performance number alone does not describe a gap.

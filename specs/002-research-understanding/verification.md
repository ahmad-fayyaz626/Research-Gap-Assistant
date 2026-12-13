# Engine 2 — Verification and handoff checklist

**Status:** Offline Engine 2 implemented with deterministic adapters for proposal and semantic support.

## Verified workflow

`run_understanding` consumes a saved Engine 1 shortlist. The worker acquires documents, indexes them in persistent ChromaDB, and saves one checked profile per study and acquired version in SQLite. The job and session keys remain the same throughout. Existing fixture and discovery entry points continue to work. The offline workflow fixture produced six checked fields for one paper, including a limitation recovered after expansion; one supported abstract-only profile; and one metadata-only outcome with zero extraction calls. A linked publisher and arXiv pair used one study slot. The exact-version paper was cited as `arxiv:2410.01234v2`.

A fixture citation resolved to an exact source span and was still rejected because that span did not support the proposed claim. Wrong-version, wrong-document, and changed-offset citations also failed. A field with full reviewed text could be marked `unreported`, while malformed model output, rejected claims, and exhausted budgets produced `insufficient_evidence`. Tests replayed a failed field commit using the saved response and charged an interrupted call against the shared budget before a bounded retry.

## Commands run

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -p test_understanding.py -v
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
.local/engine2-venv/Scripts/python.exe -c "import httpcore, unittest; unittest.main(module=None, argv=['unittest', 'discover', '-s', 'tests', '-v'])"
```

On 2026-12-09, the final direct suite passed all 73 tests, including eight acquisition, four indexing and retrieval, and five research-understanding checks. The preload command was used before fixing the existing OmniRoute test fixture to preserve Windows `PATH` during HTTPX dependency initialization. The final direct run required no preload.

For local use, `python -m research_gap.understanding --help` lists the CLI inputs, including the completed discovery job, cached embedding identity, labeled mock fixture, and explicit call, token, and time limits. The `acquisition` and `rag` dependency extras are declared in `pyproject.toml`. ChromaDB was tested with deterministic embeddings. Live extraction and claim-support quality, actual Sentence Transformers weights, and downstream Engine 3 integration remain open. The mock model sends no paper text to a hosted service.

Use a small, frozen offline corpus first. Include a permitted full-text fixture, an abstract-only source, metadata-only input, two versions of one study, and one study from a different session. Label the exact source spans before running the model. Include a fact that the initial retrieval intentionally misses and a citation that resolves to a real passage but does not support the claim.

| Check | What must happen | Covers |
| --- | --- | --- |
| RU-V01 · Scope | Wrong-session and wrong-version passages are rejected even when the cited text is identical. Page and abstract offsets round-trip to the stored text. | RU-01, RU-03 |
| RU-V02 · Extraction | The fixture produces the six expected fields with source references. A correctly located but irrelevant citation cannot validate a claim. An explicit negative passes only with a directly supporting passage. | RU-03, RU-04 |
| RU-V03 · Fallback | Initial retrieval misses the labeled fact. One allowed expansion finds it within the same version. With no budget or on retrieval failure, the field remains unknown and the outcome explains why. | RU-02, RU-04, RU-07 |
| RU-V04 · Access and unknowns | Full-text parsing failure can yield supported abstract facts. Metadata-only input yields no content facts and zero extraction calls. Unreported and insufficient evidence stay distinct. | RU-01, RU-04, RU-06 |
| RU-V05 · Model failures and limits | Invalid output, injected instructions in source text, and exhausted model budgets cannot create extra tool calls or unsupported claims. Other eligible studies can finish. | RU-03, RU-07 |
| RU-V06 · Commit and restart | Force failure during a profile write and interrupt after another profile commits. Resume without duplicate fields, profiles, study counts, or settled usage. Confirm that unresolved model attempts remain visible. | RU-05, RU-06, RU-07 |
| RU-V07 · End-to-end handoff | Feed an Engine 1 result fixture through acquisition/indexing, Engine 2, and an Engine 3 contract consumer. Prove that two versions share one study count and that each fact keeps the precise version cited. Include a failed source and preserve a partial run outcome. | RU-01–07 |
| RU-V08 · Integration compatibility | Run the worker against fresh and previous SQLite schemas. Run the existing fixture and discovery modes and the full offline suite on the merge candidate. | RU-05, RU-06 |

From the repository root, the existing regression command is:

```powershell
python -m unittest discover -s tests -v
```

Add the Engine 2 tests under the package-discoverable `tests/understanding/` directory. Run focused tests while developing and the complete suite after integrating with the worker. Keep live document or model smoke checks separate from the offline gate.

## Report quality and coverage separately

- **Citation resolution:** Of all published factual fields, how many resolve to the expected study, version, and exact source span? Structural acceptance requires every published factual citation to resolve.
- **Claim support:** Of the factual fields reviewed against labeled passages, how many are supported? Review usable but misleading citations too.
- **Completeness:** Of the labeled facts within scope, how many were found? Show what initial retrieval found and what fallback recovered. Report the counts and denominator with the result.
- **Run coverage:** Report distinct studies attempted, successfully analyzed, abstract-only, metadata-only, and failed or unavailable. Define the denominator and avoid adding overlapping categories into a total.
- **Cost and time:** Record the fixed corpus and configuration, model identity, call count, tokens, duration, and estimated cost where available. Agree on quality thresholds after the pilot.

## Record before merging the integration PR

- [ ] Attach commands, tested revision, pass/fail results, and any unverified claims.
- [ ] Confirm that the merged contract fixture matches what Engine 1, acquisition, and Engine 3 expect.
- [ ] Have a teammate follow one result from study ID to paper version, exact passage, and supported claim.
- [ ] Review known limitations and approve the handoff before starting downstream work.
## Hybrid understanding acceptance

The offline checks cover complete context accounting, source and version scope, strict schema and citation validation, per-strategy usage, and restart after interruption. Live route qualification and the fresh cohort remain separate.

The offline comparison entry point is `research_gap.understanding.strategy_workflow.run_strategies`. It accepts committed paper versions in an exact corpus and uses the one-worker lock. The provider-neutral model boundary supports retrieval-first calls, six-field batch output, and separate support calls. The Engine 2 mock compares A/B/C without calling OmniRoute. Blind grade counts are produced by `understanding.strategy_evaluation.score_paper`.

Engine 2 configuration uses `RG_ENGINE2_SETTINGS` in the same local `.env`, without changing Engine 1's `RG_OMNIROUTE_MODELS` or optional `RG_ENGINE1_OMNIROUTE_SETTINGS`. Send authenticated requests through the shared loopback gateway client using the existing `OMNIROUTE_API_KEY` and `RG_OMNIROUTE_BASE_URL`. The Engine 2 adapter defaults to unqualified and made no live endpoint requests in these checks. Mock transport covers exact routing, structured response failure, incomplete output, usage and reasoning-token accounting, and estimated charges. Actual schema compatibility, served identity, tokenizer counting method, upstream data handling, and billing still require the approved synthetic qualification. [Proposed pilot](hybrid-understanding-plan.md#proposed-first-live-pilot)

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
$env:HF_HUB_CACHE = (Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:RG_TEST_PINNED_BGE = '1'
$env:RG_TEST_PINNED_MINILM = '1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
```

The final run passed all **98 tests** with both pinned-model checks enabled. The comparison fixture used 6, 1, and 2 extraction calls for A, B, and C respectively. C filled a seeded limitation that the batch reply omitted. Replay returned identical profiles and per-strategy usage without calling the adapter again. Additional cases verify separate support-call charging, strict duplicate-key rejection, invalid-citation scoring, exact long-source slices, and preserved coverage after an over-budget request. The original MiniLM smoke initially reached its deadline during cold loading, so its test now loads the unchanged local model before timing inference.

### Included-plan route qualification · 2026-12-10

The follow-up evaluation records the original blinded claim review, bounded batched rerun, and operational regressions separately.

The existing local OmniRoute 3.8.55 registration used the official ChatGPT plan-usage OAuth scope. The project key exposed only the concrete `chatgpt/gpt-6-luna` route, and the gateway had one active upstream connection, zero model combos, zero enabled model-to-combo mappings, and no OpenAI API key attached to that connection. The same account's ChatGPT usage screen showed included allowance available and workspace credits unavailable. No gateway or account settings were changed. The local executor sets `store: false` on the upstream Responses API request. [OpenAI plan-usage documentation](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)

Two synthetic calls returned `gpt-6-luna` with a complete response and reported usage. The support schema used 116 input and 14 output tokens. The six-field extraction schema returned a correctly cited synthetic metric and used 429 input and 68 output tokens. The provider catalog displayed an input limit above the pilot's 8,000-token total context ceiling. The pilot used UTF-8 serialized request bytes plus a 1,024-token allowance as a conservative pre-dispatch bound and stored provider-reported counts separately. [Pilot limits and scope](hybrid-understanding-plan.md#proposed-first-live-pilot)

The pilot completed all six paper/strategy combinations on one connection. OmniRoute logged 59 requests including the two qualification calls. All 59 used `gpt-6-luna`. No request had a provider dollar charge or billing unit recorded. Usage consumed the workspace's included allowance. No separate paid provider or fallback was enabled.

| Strategy | Pilot calls | Reported input tokens | Reported output tokens | Combined arm wall time |
| --- | ---: | ---: | ---: | ---: |
| A · Retrieval-first | 9 | 7,620 | 747 | 144 s |
| B · Comprehensive | 24 | 12,892 | 3,177 | 267 s |
| C · Hybrid | 24 | 14,459 | 3,461 | 283 s |

One C call returned an inference-unavailable error to the client without a token count. Each comprehensive arm examined 6 of 224 planned source slices on *Adam* and 14 of 68 on *Pruning Early Exit Networks*. Semantic support checks used 20 of B's 24 calls and 16 of C's 24 calls across both papers. The pilot independently re-resolved all 57 stored claim citation spans to canonical text. Human extraction-quality scoring has not been run. [Pilot results](../../evaluation/results/engine2-included-pilot-summary.json)

The offline regression command above passed all 99 tests with both pinned-model checks enabled. The larger diagnostic dataset and fresh cohort were left untouched by this pilot.

### Original pilot independent review

One offline reviewer checked the 54 proposed claims against their canonical citations with arm identity and Luna verdict hidden. The rubric assessed entailment and scope from the citations. It did not establish paper-wide recall or empirical truth. Individual verification agreed on all 39 claims it decided and left 15 unverified. Of the 38 claims eligible for publication, none lacked citation support in the review. One unverified claim attached a high-accuracy condition to use of the metric itself, while the cited abstract attached it to similarity between approaches. [Original blinded claim review](../../evaluation/results/engine2-individual-claim-review.json)

### Credential exposure review

The earlier capture briefly showed the editor with part of the local `.env` visible. The potentially exposed credentials were `OPENALEX_API_KEY`, `CORE_API_KEY`, and `OMNIROUTE_API_KEY`. Embedding settings and the local gateway address were also visible. No credential values or prefixes are included here. Git confirmed that `.env` is ignored and untracked. Treat the three keys as potentially exposed because the capture does not establish what a viewer could reconstruct.

Rotate the OpenAlex key from account settings and choose immediate invalidation. Use CORE's account or support channel to replace and revoke its old API key. Issue a replacement restricted OmniRoute inference key, limit it to the current Luna route, deploy it to both engines through the shared local configuration, and revoke the old key. Keep paid and automatic fallback routes disabled for the replacement. Review usage logs or dashboards for unexpected traffic. No credential or provider configuration was changed during the investigation. [OpenAlex rotation](https://help.openalex.org/api/authentication/#rotating-your-key) · [OmniRoute key documentation](https://github.com/cheaper-inference/OmniRoute#quick-start)

### Batched verification rerun

The included-plan adapter stayed on the exact existing Luna route. The two papers completed 41 strategy requests and four matched-verifier requests. The gateway recorded all 45 on the same route, with zero provider dollar charges or billing units recorded. The per-arm call/token/time/rate ceilings stayed in place. The A arms used a ten-call ceiling to leave space for the paired controls within the original aggregate call ceiling. Three strategy replies had missing token telemetry and retained their reservations. Counts below are reported tokens only. [Rerun and matched-verifier results](../../evaluation/results/engine2-batched-pilot.json)

| Strategy | Calls before → after | Reported input tokens after | Reported output tokens after | Sum of arm wall times before → after |
| --- | ---: | ---: | ---: | ---: |
| A | 9 → 14 | 14,353 | 2,076 | 144 → 159 s |
| B | 24 → 11 | 11,504 | 9,704 | 267 → 215 s |
| C | 24 → 16 | 15,953 | 10,661 | 283 → 284 s |

| Paper | Canonical text | B read before → after | C read before → after |
| --- | ---: | ---: | ---: |
| Adam | 33,424 characters | 8.8% → 30.6% | 8.8% → 25.4% |
| Pruning Early Exit Networks | 11,216 characters | 33.6% → 48.6% | 33.6% → 62.0% |

Coverage counts unique canonical character intervals. The batched rerun left 127 claims unverified and published 20. A second blinded offline review covered all 20 publications and nine sampled withheld proposals. It found no unsupported publications. All 158 stored citation references re-resolved to canonical text. The eight-case matched check scored the individual verifier 8/8 and the batched verifier 7/8 against the same text judgments. Both rejected the two deliberately contradicted controls. The batched verifier incorrectly approved a claim that attached the high-accuracy condition to the use of the metric itself. This small comparison establishes a regression on a specific case. It does not establish a population-level accuracy difference.

The first B and C runs exposed competition for output-token reservations despite independent call caps. The shorter paper's B arm then stopped when the gateway reported 1,502 output tokens against the hard limit of 1,500. That arm remained incomplete and published no claims. The final C arm used the updated code with a pre-verification token reservation and a 1,468-token request cap under the unchanged hard ceiling. It issued two successful verification requests and produced ten publishable claims. Its measurements are identified separately in the result file by paper and strategy. Batched mode remains configurable with `verification_mode="batched"`. The full suite passed **102 tests** using the pinned-model command above.

## Field-centric regression and validation status

On 2026-12-10 the repository-root offline regression passed 103 tests in 85.083 seconds, including compact citation expansion, six-field extraction and zero-dispatch replay through the strategy workflow.

~~~powershell
$env:PYTHONPATH="$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
$env:HF_HUB_CACHE=(Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:RG_TEST_PINNED_BGE='1'
$env:RG_TEST_PINNED_MINILM='1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
~~~

The previously proposed 18-study manifest and independent labels were absent. A two-study validation sample with 14 source-reviewed reference items was recorded before any field-centric evaluation. It covers six fields and two ML papers, with one reviewer and limited generalizability. See [validation manifest](../../evaluation/datasets/field-profile-validation-v1.json). Current field-centric diagnostic results, validation results, and measured 25-study throughput are pending. Prior experiments do not qualify this policy.

## Final field-centric release evaluation

The full pinned offline regression command above passed 105 tests in 87.415 seconds. The tests include the scoped discovery handoff, individual review, restart replay, and stopping on payment refusal. The documented field_profiles CLI help was exercised. Both diagnostics and both frozen validation studies ran on the existing Luna route. One validation job stopped on its per-request output guard. See the [final report](../../evaluation/results/engine2-final-evaluation.md) for measured quality, costs in tokens and calls, failures, and the 25-paper projection. This supersedes the earlier pending status.

## Field-centric revision 2

The 25-study handoff regression injects a 1,537-token first reading reply, asserts the actual tokens are charged, checks coverage recovery and study identities, and replays without additional requests. The fixture includes full-text, abstract and metadata-only outcomes. The pinned offline regression command above passed all 105 tests in 81.326 seconds. The two previously evaluated ML validation papers are now regression data.

The revised two-paper Luna run used the original per-paper caps. The samples are previously inspected regression cases.

| Paper | Supported on review | Reference items | Citation checks | Read / accepted characters | Attempts | Reported input / output | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| arxiv:1605.07146v4 | 9/9 | 1/7 | 9/9 | 25129/34983 | 37 | 26781 / 18759 | 654.3 |
| arxiv:1607.06450v1 | 10/10 | 0/7 | 10/10 | 40351/40351 | 37 | 30064 / 13470 | 465.6 |

Wide Residual Networks recovered from four reported output overruns and published a partial profile. Three attempts lacked token telemetry. The new order produced experiment-specific numerical facts but retained only one of the fourteen sampled reference items across both papers. Citation and support checks do not establish completeness. [Claim-level regression results](../../evaluation/results/engine2-field-repair-evaluation.json)

Single-paper live check on Pruning Early Exit Networks (2207.03644v1): 11,216 of 11,216 accepted characters in one reading call, one targeted call and six individual checks. Total 107.1 seconds, 8,633 input and 1,146 output tokens. Four claims published. Page 4 explicitly confirms the published half-cost / 4% accuracy trade-off. The previous production snapshot for this paper used 20 calls and 240.8 seconds and omitted that trade-off. The new profile left the metrics field and a second finding unverified. This is a previously inspected diagnostic paper.

## Preliminary screening checks

Exercise screening before acquisition, exact citation identity, scoped reads and replay without model dispatch.

Question-driven Engine 2 screening passed the pinned offline regression suite with 106 tests. The screening fixture uses a preexisting initialized job database and checks one batched request before acquisition, cross-paper quote rejection, a metadata-only record, source span resolution after acquiring full text, and replay without dispatch.

The live CLI smoke used two abstracts from a scratch copy of the early-exit discovery job. Both screened in one Luna call, with 862 input tokens, 467 output tokens, and 16.0 seconds of worker time. The first profile recovered the abstract's comparison of similar accuracy at 20% of the original computational cost. The read-screening CLI retrieved both profiles from SQLite. This test establishes the screening handoff on two familiar papers. A complete 25-study latency and quality result remains unmeasured.

## Full-shortlist screening acceptance check

The 2026-12-10 check ran the screening CLI on an isolated copy of the original 25-study Engine 1 early-exit shortlist. The result included all 25 study IDs in order. All 23 selected versions with an abstract were screened and two were explicitly marked no_abstract. Eight Luna calls took 138.9 seconds and reported 8,323 input and 6,209 output tokens. All 82 saved citations resolved to exact abstract offsets, versions, and hashes. Reading back the result and replaying screen reproduced the saved payload without new calls.

The redirected Windows CLI output initially changed a curly apostrophe in one evidence quote. Screening and read-screening now emit ASCII-safe JSON. A repeat of both commands matched the SQLite result exactly, including the original Unicode text.

All 23 screened papers had a finding. Six had an explicit metrics observation and one had a limitations observation. A manual review of findings identified clauses carrying more detail than their individual quotes, including a QuickNets claim about commitment layers paired with a quote about training and inference cost. These observations remain preliminary. The first paper recovered the similar-accuracy result at 20% of original computational cost. The pruning abstract did not surface the half-compute / 4% drop result. A full-text findings lookup recovered that trade-off at ranks 4 and 7. The first paper's full-text findings lookup reached its time limit and did not return the 20% passage in the top ten. These targeted checks used the existing index, without Luna.

The measured shortlist clears the screening handoff. It does not establish full-text completeness or semantic verification across the shortlist. [Per-paper screening assessment](../../evaluation/results/engine2-screening-25-assessment.json)

## Step 1 acceptance

Check principal-result selection with a one-call verification budget, missing evidence states, and citation-preserving legacy profile reads.

Step 1 offline using the pinned regression command above reported Ran 107 tests in 73.776s and OK. Focused checks reported two passing tests in 3.298s. The one-slot fixture recorded one reading call and one verification call, with the verification assigned to the explicit principal result. The abstract fixture recorded one screening call and no calls on replay. The legacy read check loaded 25 preliminary profiles and six saved full-text workflow profiles from read-only snapshots. Live inference calls were zero. The five-paper batch shape and the new principal-result prompt still need live evaluation under the approved shortlist ceiling and answer key.

## Step 2 handoff and Step 1 follow-up checks

The handoff command uses the same database, session ID and job ID as screen. Run it with --stage handoff. It uses the active profile-compatible retrieval lock. The new lock retains the previous policy and chunk configuration and refreshes only the two digests affected by the required evidence-level contract. The historical lock and stopped production results are preserved.

The offline suite reported Ran 108 tests in 74.747s and OK. The legacy screening fixture resumed a settled three-paper batch, sent exactly one request for the remaining two papers, retained two total accounted attempts and dispatched zero on replay. A legacy attempt without a recorded verdict retains its reservation and is surfaced as unresolved. Direct construction of a preliminary paper, screening run or checked paper without evidence_level failed validation. Historical SQLite objects use explicit compatibility readers. A verified Version A returned a positive handoff count, while Version B for the same study returned zero under the same job.

The five-abstract live probe used one Luna call within a two-call ceiling. It reported 1,456 output tokens and 7,340 UTF-8 response bytes, with 32.094 seconds in the call and 33.155 seconds end to end. All five titles matched. Three papers had principal results with exact abstract quotes. The pruning abstract result covered the high-accuracy comparison. The half-compute result is a full-text fact and was not recovered here. See the [five-abstract report](../../evaluation/results/engine2-five-abstract-check.json).

The read-only handoff against the 25-paper snapshot returned 25 records with 49 saved supported claims in about 2.22 seconds including CLI startup. It made zero Luna calls. Two records had a different acquired version and received zero verified claims from that version. Indexed status describes the configured document index and can include indexed abstracts. The handoff reports full-text availability independently.

Step 3 added offline cases for missing, duplicate and foreign IDs, title mismatch, inexact quote, and unsupported numbers. The PDF-only test screened without Luna, selected the full-text route, and indexed the fixture PDF. The two focused tests passed in 3.765 seconds.

## Round A final regression

The pinned offline command above reported Ran 114 tests in 88.524s and OK. Step 7's three focused validator tests passed in 0.003s. They reject unknown and rejected fields as support for absence assertions, cap abstract observations at tentative, and require a verified explicit negative for a study-scoped absence claim. The handoff check returned all 25 rows and exactly two version mismatches, both with zero verified claims attached from the other version. Round A made zero Luna calls.

## Round B evidence checks

The citation-density rule reduced reference hits from 24 to 19 over the same 30 top-ten field queries. The five findings ranks and overall 11 of 30 evidence hits stayed the same. See the [reference locations and ranks](../../evaluation/results/engine2-round-b-reference-fix.json). Both preexisting qualitative findings resolved to their original abstract spans. Their principal slots were empty and classified as none. See the [saved findings](../../evaluation/results/engine2-saved-qualitative-findings.json).

Offline Step 5 checks passed two tests in 3.345 seconds. Step 6 and handoff checks passed nine tests in 4.180 seconds. The full pinned regression command above reported Ran 121 tests in 92.591s and OK. Covered cases include all twelve ranked passages in one reading call, logged pending work when the shared bound was reached, exact wording after one cited narrowing retry, failed retry retention, and invoking the gap gate from the handoff.

The bounded live check used six of the 30 permitted Luna calls at six per minute and took 57.0 seconds after model startup. Three reading calls consumed 39.4 seconds and three verifier calls consumed 15.6 seconds, including any adapter rate-limit wait. Each reading call contained twelve ranked passages. The pruning trade-off verified with page 4, accuracy versus FLOPs verified with pages 2 and 3, and the Layer Normalization validation-only claim was scoped to the attentive-reader experiment with page 7 evidence. No live retry was needed. Layer Normalization used its saved indexed validation paper with a one-paper fixture shortlist. [Scoped live results and ledger telemetry](../../evaluation/results/engine2-round-b-live-evidence.json)

## Final acceptance fix round

```powershell
$env:PYTHONPATH='src;.local/engine1-check-deps'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
```

The suite reported `Ran 126 tests in 61.174s` and `OK (skipped=4)`. The rate-limit test replays the 34 measured arrival times and checks that the limiter reduces eight oversubscribed rolling windows to zero. Across the two instrumented live passes, all 19 retained responses returned HTTP 200 with zero warning signals in the captured headers and body. One earlier dispatch was charged to the evaluation cap after its response hook failed before telemetry could settle. The final pass peaked at six dispatches in 60 seconds. Its shortest seven-dispatch span was 62.062 seconds. Pacing history lives with the adapter instance and the check measures a single worker.

Rechecking the ten saved statements and their exact citations used 20 of 25 available calls across both passes and the unresolved dispatch. The final pass used 14 calls and took 140.203 seconds. Luna returned seven fully supported results, including four narrowed statements. Independent quote review found five fully supported outputs and two remaining partial false accepts. The other three were unverified. The full-support acceptance criterion failed. The recheck tested the saved statements and did not run fresh extraction or score headlines. [Original seven partial outputs](../../evaluation/results/engine2-partial-support-audit.md) · [Verdicts and timing](../../evaluation/results/engine2-full-support-recheck.json)

The offline context replay added two same-page continuations to the rank-11 chunk for shortlist paper 1. For shortlist paper 22, both the metric caption and result narrative fit in one request at ranks 4 and 7. The unit fixture proved both IDs reach the verifier and survive in the cited result. That establishes the citation path. Live model citation selection for those two papers remains unmeasured. These checks used zero Luna calls.

## Restart pacing and clause-support checks

The Windows subprocess fixture killed the caller with the sixth dispatch still in flight, then reopened the same job immediately with the simulated clock unchanged. All nine dispatches fit the six-per-60-second rule, and the restarted ledger counted the unresolved call. The historical response-hook failure still has attempt 186 with 4,475 input and 2,400 output tokens reserved. It predates dispatch timestamps. The adapter uses its existing plan records to persist new dispatch times before network I/O and applies a one-window fence for older unresolved attempts without times.

The metric vocabulary check blocked QuickNets' inference-cost substitution with zero model calls. All five previously confirmed statements passed the metric check. The ExitLUT fixture supplied exact quotes from the same passage and proved that a qualifier from the softmax-path sentence cannot support the throughput sentence.

The seven-claim sample used six Luna calls, including the ExitLUT check, with 74.22 seconds of accumulated inference and pacing. ExitLUT's live reply attempted to support the claim with reformatted excerpts that failed exact matching. Four of the five supported claims passed live. The NACHOS reply quoted the condition in the same sentence as its result yet left the qualifier slot empty. The final validator recovered that exact substring from the saved reply and passed the claim on offline replay. Both false accepts remained blocked and the other five passed on replay. This targeted sample does not estimate reliability. [Saved clause outputs, dispatch timestamps and replay results](../../evaluation/results/engine2-clause-support-recheck.json)

## Concurrent screening audit, 2026-12-13

The cold-start regression covers fresh sibling reservations and dispatch timing. The dashboard demonstration screened all 15 initial studies on the first attempt in about 38 s, compared with about 146 s including retries previously. Provider response times can vary. Missing support still prevents individual observations from becoming verified facts. See the [five-engine audit](../platform/decision-first/verification.md).

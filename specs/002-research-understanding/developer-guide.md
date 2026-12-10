# Engine 2 developer handoff

Start with the [project architecture](../../ARCHITECTURE.md), then use this guide to run Engine 2 or integrate Engine 3. The [Engine 2 specification](spec.md) defines evidence and coverage behavior. The [Engine 3 comparison specification](../003-research-comparison/spec.md) defines the consumer rules.

Engine 2 is implemented and ready for integration. The latest targeted live recheck blocked both known false accepts. Four of five previously confirmed claims passed live and the fifth passed replay with the final validator. The sample does not establish verifier reliability. The fresh-paper acceptance run remains open. [Saved recheck](../../evaluation/results/engine2-clause-support-recheck.json)

## What was built

| Step | Input and behavior | Output and code |
|---|---|---|
| Abstract screening | Read the completed Engine 1 shortlist, using each study's scored version. Send up to five available abstracts per Luna call. Check exact paper IDs and title echoes, exact quotes, and cited numerical facts. Keep question relevance separate. | `PreliminaryRun` with six fields, field states, a principal-result slot, and version-bound abstract spans. A missing abstract stays `no_abstract`. [preliminary.py](../../src/research_gap/understanding/preliminary.py) |
| Document processing | Acquire permitted PDFs. Use PyMuPDF for native extraction and bounded PyMuPDF4LLM layout recovery when installed. Validate text by page and region. Preserve useful text independently of unresolved regions. | Canonical document, parser revisions, coverage gaps, page geometry, and exact text offsets. [acquisition](../../src/research_gap/acquisition/) · [document.py](../../src/research_gap/document.py) |
| Indexing and retrieval | Chunk using the pinned BGE Small tokenizer at 400 tokens with 50 overlap. Combine ChromaDB cosine search with SQLite FTS5/BM25 and deterministic field-aware queries. Filter to the exact paper/version and leave recognized bibliography out of ordinary research-field results. | Stable passage IDs that resolve to the committed source. [rag](../../src/research_gap/rag/) · [retrieval lock](../../evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json) |
| On-demand evidence | Investigate one named paper and one question. The default budget is 3 calls and 2 iterations. Each iteration can send 12 ranked passages and fitting adjacent context. A result may cite several passages. | `EvidenceResult` with the exact claim, citations, verdict, clause spans, and pending work. [on_demand.py](../../src/research_gap/understanding/on_demand.py) |
| Comprehensive escalation | Read validated text in bounded batches, consolidate observations, and use targeted RAG for material questions. Verify final field claims individually. | `StrategyRun` with six-field profiles, claim records, resource usage, and accepted-text reading coverage. [field_profiles.py](../../src/research_gap/understanding/field_profiles.py) · [strategy_engine.py](../../src/research_gap/understanding/strategy_engine.py) |
| Handoff | Read the saved records for each scored paper version. No Luna call or vector index access is needed. | `UnderstandingHandoff` with a `PaperHandoff` per study/version, including field states, index readiness, version mismatch, explicit negatives, and the verified claim count. [field_profiles.py](../../src/research_gap/understanding/field_profiles.py) |

The six field keys are `problem`, `methods`, `datasets`, `metrics`, `findings`, and `limitations`. The principal-result slot records `quantitative`, `qualitative`, or `none`, with comparator, metric, magnitude, and a quote when supported.

The individual verifier checks citation identity and text first. It then checks cited numbers, comparators, scope words, and metric terms before asking Luna for clause-level support. Fully supported clauses require exact source substrings and their applicable qualifiers. An on-demand partial verdict can trigger one evidence-anchored narrowing retry inside the same budget. Keep partially supported or unresolved claims in the audit record. Experimental MiniLM reranking and batched verification are off by default.

## Set up locally

From the repository root in PowerShell with Python 3.11 or later:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,discovery,acquisition,rag]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
New-Item -ItemType Directory -Force .local | Out-Null
```

Use your own [environment configuration](../../.env.example). Set `OPENALEX_API_KEY` and `CORE_API_KEY` for live discovery as needed. Set `OMNIROUTE_API_KEY` to the key for your local gateway and configure it to use only the included `chatgpt/gpt-6-luna` route. Leave paid providers and fallback routes disabled. Use a public test topic since the gateway can receive research ideas, titles, abstracts, and selected paper passages. Engine 1 and Engine 2 share the gateway credentials and have separate settings. Shell values take precedence over `.env`.

Download the pinned weights once when network access is available. Engine 1 uses the first command for discovery ranking. Engine 2 uses the second for retrieval. Both load the cached revisions locally at runtime.

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2', revision='1110a243fdf4706b3f48f1d95db1a4f5529b4d41')"
python -c "from huggingface_hub import snapshot_download; snapshot_download('BAAI/bge-small-en-v1.5', revision='5c38ec7c405ec4b44b94cc5a9bb96e735b38267a')"
```

For layout recovery, install the optional `pymupdf4llm` package in the same environment. The acquisition extra supplies the primary PyMuPDF parser. Record parser versions when reproducing extraction results. Without the optional fallback, unresolved regions remain visible in coverage. SQLite needs FTS5, which you can check locally:

```powershell
python -c "import sqlite3; db=sqlite3.connect(':memory:'); db.execute('CREATE VIRTUAL TABLE probe USING fts5(text)')"
```

## Run or inspect a job

Get `session_id`, `job_id`, and the selected study IDs from the completed Engine 1 job. The [Engine 1 API guide](../001-research-discovery/api-guide.md) covers setup, submission, and polling. Keep Engine 1 at the default target of 25 for the Engine 2 workflow. Start Engine 2 after discovery finishes and the worker releases the database slot.

Use the same database and storage paths throughout. For experiments, use a separate SQLite backup with its matching Chroma directory and source artifacts. Copy source files only when the acquisition permits sharing them. Start a new run or use independently prepared fixture state for a fresh evaluation. The CLI replays saved results in an existing scope.

```powershell
$scope = @("--database", ".local/jobs.sqlite", "--session-id", "<SESSION_ID>", "--job-id", "<JOB_ID>")
$storage = @("--storage", ".local/sources", "--vector-path", ".local/vectors")

# Preliminary observations
python -m research_gap.understanding.field_profiles --stage screen @scope
python -m research_gap.understanding.field_profiles --stage read-screening @scope

# Prepare sources and inspect the comparison handoff
python -m research_gap.understanding.field_profiles --stage index @scope @storage
python -m research_gap.understanding.field_profiles --stage handoff @scope

# One exact-version investigation
python -m research_gap.understanding.field_profiles --stage evidence @scope --vector-path .local/vectors --study-id "<STUDY_ID>" --field findings --question "What is the paper's principal result and its most important qualification?"

# Comprehensive escalation, when needed and budgeted for the shortlist
python -m research_gap.understanding.field_profiles --stage verify @scope @storage
```

`screen`, `evidence`, and `verify` can call Luna. `index` can fetch public PDFs and runs embeddings locally. `read-screening` and `handoff` read saved records. Always set `--stage` explicitly because the CLI default is `verify`. You can lower `--evidence-calls` and `--evidence-iterations` per request. For a named alternate version, use `--version-id` only when that version has been acquired and indexed. That evidence stays attached to its own version.

For resume, keep the same job scope, corpus, index configuration, model, and settings. The shared ledger preserves reservations, timing, settled replies, and unresolved work. Engine 2 paces at up to six dispatches per rolling minute with a 62-second safety window and stops on HTTP 402 or 429. Avoid starting concurrent analysis against the same database and gateway.

## Build Engine 3 against these contracts

### Inputs, identity, and readiness

| What Engine 3 receives | What Engine 3 must check |
|---|---|
| `load_paper_handoff(repo, index_config_key=...)` gives one readiness record per scored study version. | Use the active index key. Bind the comparison to the intended session, job, and corpus snapshot. Join evidence by `study_id` and its exact `version_id`. A title, DOI, or shortlist rank can help display a record. Use the stored identity to join it. |
| A handoff can report both the scored version and a different acquired version. | Keep alternate-version evidence attached to its own version. A mismatched acquisition contributes zero verified claims to the scored version. Count a recognized preprint and publication as one study. Preserve their individual citations and any material differences. |
| `screening_status`, `full_text_availability`, `index_status`, and `verified_claim_count` describe separate stages. | An indexed record can be abstract-only. Full-text availability says the source was acquired. Parsing may still be partial, and the answer may lie outside the examined passages. A zero count means no claim qualified for this handoff. Keep pending work, failed papers, and accessible but unexamined text visible. |
| `PreliminaryRun` from `load_preliminary_profiles(repo)` contains abstract observations and the principal-result slot. `EvidenceResult` from `investigate_paper(...)` and a comprehensive `StrategyRun` contain claim text and citations. | Use the underlying result for claims and their quotes. A handoff field label or verified count does not identify the claim, its scope, or the exact evidence. Question relevance is a retrieval hint. A qualitative principal result stays qualitative even when a later source adds numbers. |

### Field states and missing evidence

| Field state | How Engine 3 should read it |
|---|---|
| `stated` | An observation exists. Check its evidence level and the actual cited claim before using it. |
| `not_stated_in_abstract` | Screening did not record an observation for this field. Display it as unknown or “not captured in abstract screening.” The abstract may contain a relevant sentence the model missed. |
| `source_limited` | The available or examined source was insufficient. Keep the reason, such as missing text, incomplete extraction, or an unresolved check. |
| `not_found_in_full_text` | The analysis did not find it in the text it examined. Preserve the examined coverage and the uncertainty. |
| `rejected_by_verifier` | A candidate failed support checks. Keep it for audit with its reason. Leave it out of factual edges and gap support. |

In the saved screening of *Pruning Early Exit Networks*, the model left `problem` empty even though the abstract says the paper aims to reduce computational cost while keeping performance high. The qualitative comparison appeared in screening. The numerical compute and accuracy trade-off appeared in the page 4 evidence check. This is why an empty field stays unknown and why a material quantitative claim needs its own evidence.

### Evidence and gap decisions

- **Resolve every citation.** Use `resolve_abstract_span` against the scored discovery record for abstracts and `resolve_hit` against the scoped stored passage for full text. Preserve the study, version, document, canonical representation, region, page, character offsets, and verbatim text. Show an abstract location explicitly. Keep all passages when a claim depends on more than one quote. Reject citations that are missing, stale, or out of scope. [Abstract resolver](../../src/research_gap/understanding/preliminary.py) · [Passage resolver](../../src/research_gap/rag/provenance.py)
- **Check the claim as well as the citation.** Factual graph edges require a model-verified `fully_supported` claim with clause evidence and resolvable citations. An older `supported` verdict, a partial verdict, an unresolved result, or a retrieved quote by itself does not qualify. Preserve the exact wording that passed, especially after narrowing. Keep contradictory evidence and incomplete checks visible for review.
- **Compare like with like.** Preserve the original comparator, dataset and split, model or setup, metric and units, magnitude, direction, and qualifiers. Normalize labels separately from the original text. Keep percentages distinct from percentage-point changes and speed distinct from cost. A different benchmark or operating point can explain a difference. Record a conflict only when the findings are comparable, and keep the citations for both sides.
- **Call `PaperHandoff.validate_gap` for each contributing paper and the exact fields.** Honor a rejection or a tentative result. Abstract-only evidence and gaps resting on one claim stay tentative. An established gap requires fully supported evidence from at least two distinct studies and passing handoff checks. Two passages or two versions of the same study still contribute one study. `verified_basis` is a per-paper check, so Engine 3 must enforce the distinct-study requirement when aggregating.
- **Absence needs explicit evidence.** An empty matrix cell, omitted abstract field, retrieval miss, parser failure, or exhausted budget cannot establish that a topic was never studied. A study-scoped absence requires a verified explicit negative within that study's stated scope. Universal absence fails validation.
- **Show the scope of each conclusion.** “Verified” means model-verified. The earlier audit found two false accepts in a seven-output sample; the targeted recheck blocked both. Preserve counterevidence and limitations, and attach decisions to the corpus snapshot so later Engine 5 evidence can change the conclusion without rewriting the previous snapshot.

### Execution and acceptance checks

- Keep comparison a read of saved Engine 2 evidence. A new evidence request is an explicit, separately budgeted action for one named paper. It stays within the existing call budget and replay rules. Read saved status and evidence promptly while pending investigations run separately.
- Persist the comparison idempotently for its session, job, and corpus. Replaying the same records should preserve matrix rows, exact citations, distinct-study counts, and conflicts. New evidence should produce a new snapshot with the previous snapshot still available.
- Start with fixtures for an abstract screening omission, no abstract, indexed abstract-only text, partial PDF extraction, a scored/acquired version mismatch, a broken citation, partially supported and narrowed claims, and two versions of one study. Also test different benchmarks, comparable conflicting findings, one-study tentative versus two-study established decisions, and a replay with unchanged counts.

The current FastAPI routes cover Engine 1 job submission and status. Use the Engine 2 Python interfaces or CLI for integration. The handoff is a read-only summary. A bulk API for all saved claim and quote records is still an integration task. For an initial Engine 3 fixture, pass saved `EvidenceResult` and comprehensive claim records explicitly alongside the handoff.

Minimal read-only usage, with `repo` scoped to the completed job and `chunk_config` from the checked-in retrieval lock:

```python
from research_gap.understanding.field_profiles import load_paper_handoff
from research_gap.understanding.preliminary import load_preliminary_profiles

handoff = load_paper_handoff(repo, index_config_key=chunk_config.key)
screening = load_preliminary_profiles(repo)

def validate_findings(paper):
    return paper.validate_gap(("findings",), kind="hypothesis")
```

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Common blockers

| Symptom | Check |
|---|---|
| Model missing in offline mode | Cache the exact revision with the same Python environment and model-cache directory. The Engine 1 environment variables do not change Engine 2's locked BGE revision. |
| Index found without full-text evidence | Check full-text availability, acquired version, parser coverage, and index key. Keep the matching SQLite and Chroma artifacts together. |
| Locked retrieval implementation differs | Use the branch and retrieval lock together. Investigate the differing file before changing any lock digest. |
| Resume requests the same configuration | Reuse the previous scope and settings, or start a separate evaluation scope. Preserve the existing results. |
| Budget exhausted, quota reached, or telemetry missing | Keep the returned reason and pending work visible. Continue only within the approved route and limits. The ledger may charge an in-flight reservation even when a response is unavailable. |

Keep credentials, local databases, downloaded papers, and private run output out of Git. The repository contains the code and selected evaluation artifacts. A teammate needs their own local cache and an authorized discovery job or a permitted fixture.

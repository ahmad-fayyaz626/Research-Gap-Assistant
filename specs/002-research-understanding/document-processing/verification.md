# Document Processing — verification and handoff

**Status:** Initial shortlist acquisition implemented and verified. Passage indexing uses the committed `SourceDocument` handoff.

## Adaptive document processing

New acquisitions preserve a canonical representation with immutable accepted region text, original physical page numbers, line geometry, parser fingerprints, and explicit page and region gaps. Legacy sources and citations still use their committed page or abstract text. The worker checkpoints bounded native and layout attempts in SQLite. PyMuPDF4LLM can propose layout and grouping, but a recovered region must align to valid native lines in order with punctuation and text intact. The candidate cannot override accepted regions or reuse their source lines. `--processing-seconds` and `--fallback-pages` configure the per-document time and installed-layout attempt limit.

The [paired development dataset](../../../evaluation/datasets/early-exit-adaptive-v1.json) preserves all 30 queries from the five-paper frozen pilot. It uses reviewed source text and physical-page anchors to compare the historical page-offset representation with region offsets. The original corpus was kept intact. Adaptive extraction was run on a separate evaluation copy of the corpus using the original, hash-checked PDFs. BGE Small, token chunking, and ChromaDB cosine were held fixed.

| Five-paper measure | Original | Adaptive |
| --- | ---: | ---: |
| Evidence available after extraction | 6/30 | 27/30 |
| Evidence available in the passage index | 6/30 | 27/30 |
| End-to-end Recall@5 | 4/30 | 9/30 |
| End-to-end Recall@10 | 6/30 | 15/30 |
| MRR@10 | 0.0747 | 0.2219 |
| Indexed passages | 15 | 1,595 |
| Structural citation checks passed | 99/99 | 1,895/1,895 |

All five PDFs contributed native regions in the adaptive development run. The installed layout adapter was exercised without admitting additional regions in this set. Twelve indexed gold spans still missed the top ten, separate from the three spans unavailable after extraction. Adaptive parser subprocesses recorded 188.6 seconds of summed wall time, 247.1 seconds of summed CPU time, and a maximum parser working set of 298,827,776 bytes. Indexing took 128.7 seconds against the original 3.8 seconds. Passage count changed substantially and other development work overlapped this run, so these timings are descriptive. No region-boundary or duplicate-source-line violations were recorded. [Original scores](../../../evaluation/results/early-exit-adaptive-baseline.json) · [Adaptive scores](../../../evaluation/results/early-exit-adaptive-candidate.json)

The [holdout lock](../../../evaluation/datasets/adaptive-holdout-v1-lock.json) records parser versions, code and source hashes, and the fixed 60-second per-document budget, 20-second parser operation cap, eight-page native batches, and eight fallback pages per document. The 12 PDFs were acquired before their contents were opened, and the parser and chunker fingerprints were checked again after processing. Two unavailable initial revisions were replaced with available revisions of the same works before review. The set covers varied native layouts, math, and tables. It has no independently verified image-only stratum. Of 72 planned field slots, two theory-paper dataset slots were inapplicable. A single visual reviewer froze the other 70 original-page evidence anchors before retrieval scoring. [Holdout labels](../../../evaluation/datasets/adaptive-holdout-v1.json)

### Locked holdout results

| Measure | Result | Acceptance |
| --- | ---: | --- |
| Evidence available after extraction | 67/70 (95.7%) | Meets 90% |
| Evidence available in the index | 67/70 (95.7%) | Coverage diagnostic |
| End-to-end Recall@5 | 16/70 (22.9%) | Ranking diagnostic |
| End-to-end Recall@10 | 19/70 (27.1%) | Below 85% |
| Recall@10 among indexed evidence | 19/67 (28.4%) | Ranking diagnostic |
| MRR@10 | 0.1234 | Ranking diagnostic |
| Structural citation resolution checks | 3,627/3,627 (100%) | Meets 100% for checked citations |
| Chunks crossing a quarantined region or active duplicated source lines | 0 / 0 | Meets both zero-violation checks |

Forty-eight top-ten misses involved evidence already present in the index. The other three missed the strict extraction match. Adam's rotated training-cost axis was quarantined, the autoencoder dataset label ran into a superscript footnote merged with the expected text, and the NeRF PSNR table-header anchor was unavailable at its designated location. The NeRF caption provided related text and the scorer retained the frozen location. All 12 documents had partial coverage. PyMuPDF4LLM contributed seven aligned, previously unclaimed regions across four holdout PDFs.

Parser subprocesses used 441.6 seconds of summed wall time, 612.8 seconds of summed CPU time, and a maximum reported parser working set of 290,783,232 bytes. The index contained 2,927 passages and took 197.7 seconds to build. Median and p95 query times were 66.4 and 85.5 ms. CPU time sums across parser threads. The reported peak is for a parser subprocess and excludes BGE index memory. Timings are one measured local run. Citation resolution checks are structural, with evidence relevance scored separately against reviewed spans. [Per-paper and per-query results](../../../evaluation/results/adaptive-holdout-v1.json)

The full offline regression suite passed all **82 tests** with the pinned BGE checks enabled. New tests cover duplicate source-line rejection, ordered fallback alignment including negation, physical page offsets without cross-gap chunks, and reuse of a settled parser checkpoint without a second study charge.

```powershell
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
$env:HF_HUB_CACHE = (Resolve-Path .local/huggingface/hub).Path
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:RG_TEST_PINNED_BGE = '1'
.local/engine2-venv/Scripts/python.exe -m unittest discover -s tests -v
$holdoutDb = (Get-Content -Raw .local/adaptive-holdout/corpus.json | ConvertFrom-Json).database
.local/engine2-venv/Scripts/python.exe -m research_gap.adaptive_evaluation --dataset evaluation/datasets/adaptive-holdout-v1.json --database "$holdoutDb" --output evaluation/results/adaptive-holdout-v1.json
```

## Stage results

Eight offline checks cover two-column reading order across full-width headings, ordered block geometry and exact offsets, corrupt, encrypted and image-only inputs, incomplete page extraction, blocked URLs and redirects, transfer limits, HTTP retry, version drift, crash replay, and additive migration on a populated schema copy. The CLI check runs acquisition against a completed discovery result in SQLite. Use `python -m research_gap.acquisition --database <path> --session-id <id> --job-id <id> --storage <path> --seconds <budget>`.

The real-paper check used arXiv `1512.03385v1`. Page 1 was visually checked against the extracted abstract, left-column introduction, right column and figure caption. Rotated stamps and axis labels keep geometry and offsets and follow the horizontal blocks. The full PDF fails conservatively on invalid characters in figure text starting on page 2. Its PDF bytes and any exact-version abstract remain available, and partial page text is withheld from indexing. OCR and visual table reconstruction are outside this parser. The copyright or license for an individual PDF remains determined by its source.

## Commands run

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -p test_acquisition.py -v
$env:PYTHONPATH = "$((Resolve-Path src).Path);$((Resolve-Path .local/engine1-check-deps).Path)"
python -c "import httpcore, unittest; unittest.main(module=None, argv=['unittest', 'discover', '-s', 'tests', '-v'])"
```

The suite used the existing Windows `httpcore` preload workaround documented in Engine 1 verification. Legacy discovery records with undifferentiated links fall back to their abstracts unless they contain an exact arXiv version identifier. New provider records carry explicit PDF candidates alongside the existing location list.

## How Document Processing works

```text
Engine 1 shortlist (or Engine 5 critic studies)
  -> Check 45-study cap & committed replay state in SQLite
  -> Reserve (job_id, study_id) slot -> Validate URL/IP -> Stream <= 25 MB PDF
  -> Parse 1-based pages (or fall back to exact-version abstract / metadata_only)
  -> Commit local files + SourceDocument + CorpusSnapshot for RAG & Engine 2
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| DP-V01 · SSRF & transfer bounds | Mocked HTTP rejects `file://`, loopback/private/link-local IPs, private redirects, non-PDF payloads, and `> 25 MB` responses with zero retries and zero leftover files. | DP-02, DP-03, DP-07 |
| DP-V02 · Availability vs parsing | Valid PDF produces `full_text` + `parsed` + `1`-based `pages`; corrupt/encrypted/empty PDF produces `full_text` + `failed` + preserved `abstract`; `403` without abstract produces `metadata_only`. | DP-05, DP-06 |
| DP-V03 · Preprint slots & version drift | Preprint/published pair consumes `1` attempted study slot; acquiring an arXiv PDF for a publisher-scored study records both `scored_version_id` and `acquired_version_id`. | DP-01, DP-04 |
| DP-V04 · 45-study cap & replay | Attempting a 46th unique study blocks before network dispatch. Interrupting after 2 of 4 studies and resuming finishes the remaining 2 with `4` total attempted studies. | DP-01, DP-08 |
| DP-V05 · Schema migration | `JobRepository.initialize()` succeeds cleanly on both an empty database and a copy of a populated Milestone 3 database. | DP-08 |

## Report coverage separately

Record `attempted_studies`, `full_text_parsed`, `full_text_failed_with_abstract`, `abstract_only`, `metadata_only`, and `failed_fetches` as distinct counts, ensuring `scored_version_id` vs `acquired_version_id` mismatches are explicitly exposed.

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before merging

- [ ] Tested commit/revision, exact commands, and pass/fail results recorded here.
- [ ] `AcquisitionBatchResult` verified against `rag/` (`RG-T01`) and `understanding/` (`RU-T01`) handoff fixtures.
- [ ] Limitations and optional live open-access fetch check outcome kept separate from the offline suite.

### 2026-12-11 · CORE downloads through the CORE API

- **Problem.** Every `core.ac.uk/download/<id>.pdf` link returned HTTP 403 to automated clients in the live runs, whatever the headers.
- **Fix** (owner-approved). With `CORE_API_KEY`, `PdfFetcher` reads `https://api.core.ac.uk/v3/outputs/<id>/download`.
  - The key goes only to that HTTPS host. It is never sent to a redirect target and never logged.
  - CORE redirects arXiv-sourced outputs to the arXiv abstract page over plain HTTP. That redirect is mapped to the canonical keyless `https://arxiv.org/pdf/<id>`; every other downgrade stays blocked.
  - The fast path (`python -m research_gap.gaps`) and the Engine 2 stage command pass the key. The standalone acquisition command and fixture mode do not.
- **Tests.** `tests/test_acquisition.py::test_core_download_links_use_the_api_key_only_on_the_api_host`.
- **Live.** Outputs 530230895, 618079184 and 587768131 now download as PDFs (2–5 s each).
- **The fast path's `--fallback-pages 0`.** The layout re-parse added 0 characters on two live PDFs and cost about 40 s per PDF, so the fast path skips it. The standalone command keeps 8.

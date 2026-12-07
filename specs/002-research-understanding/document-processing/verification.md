# Document Processing — verification and handoff

**Status:** Planned. Implementation and tests have not run.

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

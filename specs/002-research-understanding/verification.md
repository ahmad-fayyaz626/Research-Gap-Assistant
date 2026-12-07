# Engine 2 — Verification and handoff checklist

**Status:** Planned. Engine 2 implementation and tests have not run.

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

# Controlled Evaluation — verification and handoff

**Status:** Planned. Implementation and experiment runs have not started.

## How Controlled Evaluation works

```text
Frozen Dataset (Starting Corpus + Discoverable Pool + Pre-Labeled Passages)
  -> Matched EvaluationConfig (same Model, Local Embedder, Pilot-Calibrated GlobalLimits)
  -> Run 4 Systems [basic_llm | standard_rag | fixed_sequential | adaptive_agentic] (network isolated)
  -> Automated Scorer (citation resolution, fallback completeness, latency, tokens, cost, uncertain rates)
  -> Blind Team Rubric Scoring -> Final Comparison Report & Limitations in evaluation/results/
```

## Checks

| Check | What must happen | Covers |
| --- | --- | --- |
| EX-V01 · Frozen isolation | Running all 4 runners against `edge-latency-v1` and frozen evaluation suites succeeds offline and aborts immediately on any outbound literature-API attempt. | EX-02, EX-03 |
| EX-V02 · Matched-control guard | Comparative runner enforces identical model identity, starting corpus, pool, and `GlobalLimits` across `fixed_sequential` and `adaptive_agentic`. | EX-01 |
| EX-V03 · Full denominators & blinding | Scorer preserves `uncertain` and failed topics in denominators and accurately records fallback recovery; blind exports strip system identifiers. | EX-05, EX-06, EX-07 |
| EX-V04 · Pilot & final delivery | Pilot calibration justifies default budgets; final 4-system comparison, independent team ratings, and limitations are archived in `evaluation/results/`. | EX-04, EX-05, EX-06 |

## Report quality, uncertainty, and cost together

Report citation resolution rate, extraction completeness (highlighting fallback delta), decision accuracy, `uncertain` rate, reviewer disagreement notes, mean/p95 latency, tokens, and estimated cost across all systems without hiding failed or uncertain cases. Keep live operational demo outputs strictly separate from `evaluation/results/`.

## Reproduce

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
```

## Record before closing Milestone 9

- [ ] Tested commit/revision, commands, and offline harness pass results recorded here.
- [ ] Pilot calibration config and justification recorded before running final benchmark.
- [ ] Independent team rubric scores collected and aggregated with explicit limitations.
- [ ] Live operational demo verified separately in the dashboard (Milestone 8).

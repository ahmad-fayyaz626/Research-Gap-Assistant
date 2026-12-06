# Milestone 1 — Verification and handoff

**Result:** Local checks passed. Team review is pending before milestone 2.

## Run it

From the repository root in PowerShell with Python 3.11 or newer and Pydantic 2 installed:

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m unittest discover -s tests -v
python -m research_gap evaluation/datasets/edge-latency-v1.json
```

For a fresh environment, `python -m pip install -e .` installs the package and its dependency. The checks themselves use local data and require no account, API keys, or network access.

## What passed

Ran nine tests on Python 3.14.3 with Pydantic 2.13.4. The command validated a research session and the evidence supplied with it. The starting corpus reported two unique studies, with a preprint and its publication counted once. The wider corpus reported three. The expected gap outcome was uncertain in the starting corpus and rejected in the wider corpus, with the exact counterexample printed from page 1.

The negative cases rejected incorrect quotes, cross-session documents, a passage linked to the wrong study, evidence outside the corpus examined, an unknown field given a value, rejection without counterevidence, and reversed search dates. Invalid fixture input also returned a nonzero command exit code.

These checks validate references and expected labels in a synthetic fixture. They do not measure an AI model's ability to reason or establish that these are real paper findings. Teammates can rehearse independent labeling with the [review rubric](../../evaluation/datasets/README.md).

## What the next teammate gets

Use the shared contracts in [contracts.py](../../src/research_gap/contracts.py) and the frozen example in [edge-latency-v1.json](../../evaluation/datasets/edge-latency-v1.json). The session ID connects the research artifacts. One study ID can have several paper versions. Each passage resolves to the exact source document and location. Each decision records the candidate revision and corpus it examined.

Milestone 2 can now use the session contract and fixture as inputs for a job runner demonstration. That milestone owns job IDs, SQLite persistence, checkpoints, and worker restart behavior. The CLI is a fixture walkthrough. It does not perform those operations. Review this handoff together before starting that work.

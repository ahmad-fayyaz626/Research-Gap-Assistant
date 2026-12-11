# Frozen research examples

[edge-latency-v1.json](edge-latency-v1.json) is a synthetic example for testing handoffs. It contains invented studies and labels. It is suitable for contract checks and reviewer practice, not for measuring real research quality.

Reviewers can label each passage independently before looking at the expected labels in the fixture.

| Label | How to apply it |
| --- | --- |
| Supports | The passage directly supports the scoped claim or part of its rationale. Say which. |
| Conflicts | The passage reports a finding that contradicts the claim under comparable conditions. |
| Insufficient | The passage is missing, unclear, or covers a different setup. |
| Unreported | The specific field is absent from the material examined. Record what you examined. |
| Explicit negative | The passage expressly says the event did not happen or the measure was not reported. Keep the exact citation. |

Check identity, version, location, and whether the text actually supports the statement. For example, a passage saying one study omitted latency supports a limitation of that study. It does not establish that other studies never measured latency. If two reviewers disagree, record both labels and agree on a reason before freezing new evaluation data. Keep new editions under a new fixture ID.

## Engine 3 comparison datasets (frozen 2026-12-11)

These datasets are specified in the [Engine 3 final plan](../../specs/003-research-comparison/final_plan.md#8-frozen-evaluation-datasets) and were frozen on 2026-12-11. The review, decisions R1–R15, the reviewer record and the SHA-256 hashes are in [dataset-review.md](../../specs/003-research-comparison/dataset-review.md). Their expected outputs are hand-written and reviewed, then frozen in task RC-T01b **before** the code that produces them. Every record carries an `origin` of `edge-latency-v1`, `engine3_synthetic` or `engine2_contract_shaped_synthetic`. Change a frozen dataset only by publishing it under a new ID.

| Dataset | Derived from | Contents | Used for |
| --- | --- | --- | --- |
| `edge-latency-comparison-v1.json` | `edge-latency-v1` (by SHA-256; v1 stays unchanged) | v1's studies, versions, documents, passages and corpora; Engine 3 claim records with clause evidence; expected matrix, edges, counts and conflicts for `starting-v1` and `expanded-v2` | RC-01 to RC-07 acceptance |
| `engine3-normalization-labels-v1.json` | — | 77 labeled label pairs: 32 equivalent and 45 hard negatives (for example ResNet-50/101, CIFAR-10/100, top-1/top-5, −20 °C/20 °C) | Normalization merge precision and recall |
| `engine3-scenarios-v1.json` | — | 23 multi-study scenarios with full expected outputs (version mismatch, gate failures, unknown states, conflict kinds, gap checks), plus 9 gap-aggregation cases | Golden and component accuracy |

Two choices in `edge-latency-comparison-v1` are synthetic and must stay labeled as such: analyzing both versions of `benchmark` (real Engine 2 analyzes one version per study per job), and the `latency` metric label on `counterexample` (recall for "median inference latency" phrasing is measured separately in the scenarios set).
